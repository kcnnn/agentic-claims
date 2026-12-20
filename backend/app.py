import hashlib
import httpx
from . import documents, intelligence
from . import tables, audit, semantic, scope, explanation, evidence, supplement, supervisor
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4
from threading import Lock
import sqlite3,json,time,os,csv,io
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import Response, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Literal
from .engine import UnsupportedLayout, extract_with_coverage, run, STAGES, money
from .fixtures import CASES,sample

ROOT=Path(__file__).resolve().parents[1]
DB=Path(os.getenv('CLAIMS_DB',str(ROOT/'data'/'claims.sqlite3')))
app=FastAPI(title='Agentic Claims OS',version='0.1.0')
LOCK=Lock()
def now(): return datetime.now(timezone.utc).isoformat()
SCHEMA_VERSION='2'
def connect():
    DB.parent.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(DB,timeout=15)
    conn.execute('CREATE TABLE IF NOT EXISTS claims (id TEXT PRIMARY KEY, state TEXT NOT NULL, carrier BLOB NOT NULL, contractor BLOB NOT NULL)')
    for col,ddl in (('title','TEXT'),('status','TEXT'),('created','TEXT'),('version','INTEGER NOT NULL DEFAULT 1')):
        if col not in {r[1] for r in conn.execute('PRAGMA table_info(claims)')}: conn.execute(f'ALTER TABLE claims ADD COLUMN {col} {ddl}')
    conn.execute('CREATE TABLE IF NOT EXISTS eval_runs (id INTEGER PRIMARY KEY, result TEXT NOT NULL)')
    conn.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
    conn.execute('CREATE TABLE IF NOT EXISTS audit_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, claim_id TEXT NOT NULL, at TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL, prev TEXT NOT NULL, hash TEXT NOT NULL)')
    conn.execute('CREATE INDEX IF NOT EXISTS audit_by_claim ON audit_events (claim_id, seq)')
    for verb in ('UPDATE','DELETE'):
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS audit_no_{verb.lower()} BEFORE {verb} ON audit_events BEGIN SELECT RAISE(ABORT,'audit events are append-only'); END")
    if (conn.execute("SELECT value FROM meta WHERE key='schema'").fetchone() or [None])[0]!=SCHEMA_VERSION: migrate(conn)
    return conn

def migrate(conn):
    """v1 -> v2: move the audit list out of each claim blob into audit_events and fill the summary columns. Idempotent."""
    conn.execute('BEGIN IMMEDIATE')
    try:
        if (conn.execute("SELECT value FROM meta WHERE key='schema'").fetchone() or [None])[0]!=SCHEMA_VERSION:
            for cid,blob in conn.execute('SELECT id,state FROM claims').fetchall():
                st=json.loads(blob); legacy=st.pop('audit',None)
                if legacy and not conn.execute('SELECT 1 FROM audit_events WHERE claim_id=?',(cid,)).fetchone():
                    append_events(conn,cid,legacy)
                conn.execute('UPDATE claims SET state=?,title=?,status=?,created=? WHERE id=?',(json.dumps(st),st.get('title'),st.get('status'),st.get('created'),cid))
            conn.execute("INSERT OR REPLACE INTO meta VALUES ('schema',?)",(SCHEMA_VERSION,))
        conn.commit()
    except BaseException:
        conn.rollback(); raise

def append_events(conn,cid,events):
    """Chain and insert events that have no seq yet; stamps seq on each dict."""
    row=conn.execute('SELECT hash FROM audit_events WHERE claim_id=? ORDER BY seq DESC LIMIT 1',(cid,)).fetchone()
    prev=row[0] if row else audit.GENESIS
    for e in events:
        if 'seq' in e: continue
        h=audit.digest(prev,cid,e['at'],e['action'],e['detail'])
        e['seq']=conn.execute('INSERT INTO audit_events (claim_id,at,action,detail,prev,hash) VALUES (?,?,?,?,?,?)',(cid,e['at'],e['action'],e['detail'],prev,h)).lastrowid
        prev=h

def save(state,a=None,b=None):
    """Write one claim. The audit list lives in audit_events (append-only) and is stripped from the blob. A state
    that carries a version (_v) is rejected with 409 if someone else saved the claim since it was loaded."""
    if state.get('supervisor', {}).get('phase') == 'review' and state['status']=='review':
        supervisor.route(state)
        state['supervisor']['remaining'] = len(list(supervisor.plan(state)))
    blob=json.dumps({k:v for k,v in state.items() if k not in ('audit','_v')})
    with closing(connect()) as c:
        try:
            c.execute('BEGIN IMMEDIATE')
            if a is not None:
                version=1
                c.execute('INSERT INTO claims (id,state,carrier,contractor,title,status,created,version) VALUES (?,?,?,?,?,?,?,?)',(state['id'],blob,a,b,state.get('title'),state.get('status'),state.get('created'),version))
            else:
                row=c.execute('SELECT version FROM claims WHERE id=?',(state['id'],)).fetchone()
                if not row: raise HTTPException(404,'Claim not found')
                if state.get('_v') is not None and state['_v']!=row[0]: raise HTTPException(409,'Claim changed since it was loaded. Reload and retry.')
                version=row[0]+1
                c.execute('UPDATE claims SET state=?,title=?,status=?,version=? WHERE id=?',(blob,state.get('title'),state.get('status'),version,state['id']))
            append_events(c,state['id'],state['audit'])
            c.commit()
        except BaseException:
            c.rollback(); raise
    state['_v']=version

def load(cid):
    with closing(connect()) as c:
        c.execute('BEGIN')
        row=c.execute('SELECT state,carrier,contractor,version FROM claims WHERE id=?',(cid,)).fetchone()
        events=c.execute('SELECT seq,at,action,detail FROM audit_events WHERE claim_id=? ORDER BY seq',(cid,)).fetchall()
        c.rollback()
    if not row: raise HTTPException(404,'Claim not found')
    state=json.loads(row[0]); state['audit']=[dict(seq=q,at=t,action=a,detail=d) for q,t,a,d in events]; state['_v']=row[3]
    return state,row[1],row[2]

def event(s,action,detail): s['audit'].append(dict(at=now(),action=action,detail=detail))
def create(title,a,b,an,bn):
    s=dict(id='CLM-'+uuid4().hex[:8].upper(),title=title.strip()[:100] or 'Untitled claim',created=now(),status='ready',files=[an,bn],
           tasks=[dict(id=k,name=n,description=d,status='pending',elapsed_ms=None,error=None,mode='Deterministic worker',depends_on=[STAGES[i-1][0]] if i else []) for i,(k,n,d) in enumerate(STAGES)],
           result=None,audit=[],error=None)
    event(s,'Created','Two source documents saved locally'); save(s,a,b); return s

@app.get('/api/claims')
def list_claims(summary:bool=False):
    with closing(connect()) as c:
        if summary:
            # Reads columns only: never parses a claim blob, so cost does not grow with claim size.
            return [dict(id=i,title=t,status=st,created=cr,version=v) for i,t,st,cr,v in c.execute('SELECT id,title,status,created,version FROM claims ORDER BY rowid DESC')]
        c.execute('BEGIN')
        rows=c.execute('SELECT state,version FROM claims ORDER BY rowid DESC').fetchall()
        events={}
        for seq,cid,at,action,detail in c.execute('SELECT seq,claim_id,at,action,detail FROM audit_events ORDER BY seq'): events.setdefault(cid,[]).append(dict(seq=seq,at=at,action=action,detail=detail))
        c.rollback()
    out=[]
    for blob,version in rows:
        st=json.loads(blob); st['audit']=events.get(st['id'],[]); st['_v']=version; out.append(st)
    return out
@app.get('/api/claims/{cid}/audit/verify')
def verify_audit(cid):
    load(cid)
    with closing(connect()) as c:
        rows=c.execute('SELECT seq,at,action,detail,prev,hash FROM audit_events WHERE claim_id=? ORDER BY seq',(cid,)).fetchall()
    ok,broken,head=audit.verify(cid,rows)
    return dict(ok=ok,events=len(rows),broken_at=broken,head=head,keyed=bool(os.getenv('AUDIT_HMAC_KEY')))
@app.get('/api/claims/{cid}')
def get_claim(cid): return load(cid)[0]
@app.get('/api/samples')
def samples(): return [dict(id=i,title=c[0]) for i,c in enumerate(CASES,1)]
@app.post('/api/samples/{idx}')
def use_sample(idx:int):
    if not 1<=idx<=len(CASES): raise HTTPException(404,'Sample not found')
    a,b=sample(idx); return create(CASES[idx-1][0],a,b,f'{idx:02d}-carrier.pdf',f'{idx:02d}-contractor.pdf')

@app.post('/api/claims')
async def upload(title:str=Form(...),carrier:UploadFile=File(...),contractor:UploadFile=File(...)):
    a=await carrier.read(10*1024*1024+1); b=await contractor.read(10*1024*1024+1)
    names = [Path(f.filename or 'estimate.pdf').name for f in (carrier,contractor)]
    for name,data in zip(names,(a,b)):
        if len(data)>10*1024*1024:
            raise HTTPException(400,'Limit: 10 MB per file.')
        try:
            tables.file_type(name,data)
        except ValueError:
            raise HTTPException(400,'Use text PDF, UTF-8 CSV or Excel .xlsx files with matching extensions.')
    return create(title,a,b,*names)

@app.get('/api/claims/{cid}/source/{side}')
def source(cid,side:Literal['carrier','contractor']):
    s,a,b=load(cid)
    data = a if side=='carrier' else b
    kind = 'pdf' if data.startswith(b'%PDF-') else 'xlsx' if data.startswith(b'PK\x03\x04') else 'csv'
    return Response(data,media_type=tables.MIME[kind],headers={
        'Content-Disposition':f'attachment; filename="{cid}-{side}.{kind}"','X-Content-Type-Options':'nosniff'})

class ColumnMap(BaseModel):
    version: int
    columns: list[str] = Field(min_length=5,max_length=64)


def mapping_source(cid,side):
    state,a,b=load(cid)
    if state['status'] not in ('ready','failed') or cid in SUPERVISING:
        raise HTTPException(409,'Mappings are locked during and after comparison.')
    if side in state.get('documents',{}):
        raise HTTPException(409,'Map scan columns in the transcription editor.')
    index = 0 if side=='carrier' else 1
    return state, (a if not index else b, 'AB'[index], state['files'][index])


@app.get('/api/claims/{cid}/mapping/{side}')
def preview_columns(cid,side:Literal['carrier','contractor']):
    state,source=mapping_source(cid,side)
    try:
        preview=extract_with_coverage(*source,preview=True)
    except ValueError as exc:
        raise HTTPException(422,str(exc))
    return dict(**preview,version=state['_v'],saved=state.get('mappings',{}).get(side))


def check_columns(cid,side,body):
    state,source=mapping_source(cid,side)
    if state['_v']!=body.version:
        raise HTTPException(409,'Claim changed. Reopen the column editor.')
    try:
        rows,coverage=extract_with_coverage(*source,columns=body.columns)
    except ValueError as exc:
        raise HTTPException(422,str(exc))
    return state,dict(count=len(rows),total_cents=sum(r['amount_cents'] for r in rows),
                      checked=coverage.get('row_check')=='confirmed',sample=rows[:3])


@app.post('/api/claims/{cid}/mapping/{side}/validate')
def validate_mapping(cid,side:Literal['carrier','contractor'],body:ColumnMap):
    return check_columns(cid,side,body)[1]


@app.post('/api/claims/{cid}/mapping/{side}')
def apply_mapping(cid,side:Literal['carrier','contractor'],body:ColumnMap):
    state,summary=check_columns(cid,side,body)
    state.setdefault('mappings',{})[side]=body.columns
    state.update(status='ready',error=None)
    event(state,'Columns mapped',f"{side} · {summary['count']} rows · "+', '.join(body.columns))
    save(state)
    return state


def document_source(cid,side):
    state,a,b = load(cid)
    data = a if side=='carrier' else b
    if not data.startswith(b'%PDF-'):
        raise HTTPException(422,'Page previews and OCR require a PDF.')
    return state,data


def authorize_document(state,body):
    if not body.allow_openai:
        raise HTTPException(403,'Explicit permission required for OpenAI document processing.')
    if state['_v']!=body.version or state['status'] not in ('ready','failed') or state['id'] in SUPERVISING:
        raise HTTPException(409,'Document changed or comparison started. Reload before retrying.')


def require_document_key():
    if not os.getenv('OPENAI_API_KEY'):
        raise HTTPException(503,'Set OPENAI_API_KEY on the server or use the local tools.')


def document_proposal(state,side,operation,fn,source):
    try:
        result,usage=fn(source)
    except (httpx.HTTPError,ValueError,KeyError,TypeError,IndexError):
        raise HTTPException(502,'OpenAI returned no usable proposal. Check the model, credentials and input.')
    state.setdefault('document_usage',[]).append(dict(**usage,side=side,operation=operation,at=now()))
    event(state,'OpenAI document proposal',f"{side} · {operation} · {usage['model']}")
    return result,usage


@app.post('/api/claims/{cid}/mapping/{side}/ai')
def suggest_columns(cid,side:Literal['carrier','contractor'],body:intelligence.Request):
    state,source=mapping_source(cid,side)
    authorize_document(state,body)
    require_document_key()
    try:
        preview=extract_with_coverage(*source,preview=True)
    except ValueError as exc:
        raise HTTPException(422,str(exc))
    proposal,_=document_proposal(state,side,'columns',intelligence.propose,preview)
    state.setdefault('column_advice',{})[side]=proposal
    save(state)
    return state


@app.post('/api/claims/{cid}/documents/{side}/intelligence')
def analyze_document(cid,side:Literal['carrier','contractor'],body:intelligence.Request):
    state,data=document_source(cid,side)
    authorize_document(state,body)
    if side in state.get('documents',{}):
        raise HTTPException(409,'Review the existing transcription first.')
    index=0 if side=='carrier' else 1
    args=(data,'AB'[index],state['files'][index])
    try:
        rows,cov=extract_with_coverage(*args,columns=state.get('mappings',{}).get(side))
    except UnsupportedLayout:
        pass
    except ValueError as exc:
        raise HTTPException(422,str(exc))
    else:
        if cov['ignored_with_amounts']:
            raise HTTPException(422,'Inspect skipped monetary text before proceeding.')
        return dict(method='local',rows=len(rows))
    require_document_key()
    try:
        content=intelligence.images(data)
    except Exception:
        raise HTTPException(422,'Use up to five renderable PDF pages. Check for hidden text, fixed records and rendering limits.')
    pages,usage=document_proposal(state,side,'vision',intelligence.transcribe,content)
    doc=dict(method='vision',model=usage['model'],pages=pages,digest=hashlib.sha256(data).hexdigest())
    try:
        documents.reviewed(*args,dict(doc,confirmed=[p['text'] for p in pages]))
    except ValueError as exc:
        doc['warning']=str(exc)
    state.setdefault('documents',{})[side]=doc
    # Existing mappings stay attached to the original file if the draft is discarded.
    state.update(status='ready',error=None)
    save(state)
    return state


@app.post('/api/claims/{cid}/documents/{side}/discard-vision')
def discard_vision(cid,side:Literal['carrier','contractor'],version:int):
    with LOCK:
        state,_=document_source(cid,side)
        doc=state.get('documents',{}).get(side,{})
        if (state['_v']!=version or state['status'] not in ('ready','failed')
                or doc.get('method')!='vision' or doc.get('confirmed')):
            raise HTTPException(409,'Only a current unconfirmed vision draft can be discarded.')
        del state['documents'][side]
        event(state,'Vision draft discarded',side)
        save(state)
        return state


@app.get('/api/claims/{cid}/documents/{side}/pages/{page}')
def preview_page(cid,side:Literal['carrier','contractor'],page:int):
    _,data = document_source(cid,side)
    try:
        count = len(documents.read_pdf(data).pages)
        if not 1<=page<=count:
            raise ValueError('Page outside document.')
        return Response(documents.render(data,page),media_type='image/png',
                        headers={'X-Page-Count':str(count),'Cache-Control':'no-store'})
    except ValueError as exc:
        raise HTTPException(422,str(exc))


@app.post('/api/claims/{cid}/documents/{side}/ocr')
def scan_document(cid,side:Literal['carrier','contractor']):
    state,data = document_source(cid,side)
    if state['status'] not in ('ready','failed'):
        raise HTTPException(409,'OCR must precede comparison.')
    if side in state.get('documents',{}):
        return state
    try:
        pages = documents.recognize(data)
    except ValueError as exc:
        raise HTTPException(422,str(exc))
    state.setdefault('documents',{})[side] = dict(pages=pages,digest=hashlib.sha256(data).hexdigest())
    state.update(status='ready',error=None)
    event(state,'OCR captured',f'{side} · {len(pages)} pages awaiting review')
    save(state)
    return state


@app.post('/api/claims/{cid}/documents/{side}/columns')
def scan_columns(cid,side:Literal['carrier','contractor'],pages:list[str]):
    state,_ = document_source(cid,side)
    doc = state.get('documents',{}).get(side)
    if not doc or len(pages)!=len(doc['pages']) or any(len(p)>40000 for p in pages):
        raise HTTPException(422,'Provide the current transcription for each scanned page.')
    try:
        return tables.preview_grid(tables.pdf_rows(pages),'ocr')
    except ValueError as exc:
        raise HTTPException(422,str(exc))


@app.post('/api/claims/{cid}/documents/{side}/confirm')
def confirm_document(cid,side:Literal['carrier','contractor'],body:documents.Confirmation):
    with LOCK:
        state,data = document_source(cid,side)
        doc = state.get('documents',{}).get(side)
        if not doc or state['status'] not in ('ready','failed') or body.version!=state['_v']:
            raise HTTPException(409,'Reload the current transcription before editing.')
        if not body.reviewer.strip():
            raise HTTPException(422,'Reviewer required.')
        doc.update(columns=body.columns,confirmed=body.pages,reviewer=body.reviewer.strip(),at=now())
        index = 0 if side=='carrier' else 1
        try:
            rows,_ = documents.reviewed(data,'AB'[index],state['files'][index],doc)
        except ValueError as exc:
            raise HTTPException(422,str(exc))
        event(state,'Vision confirmed' if doc.get('method')=='vision' else 'OCR confirmed',f"{side} · {len(rows)} rows by {doc['reviewer']}")
        save(state)
        return state


@app.post('/api/claims/{cid}/run')
def execute(cid):
    # Single local workflow worker; a durable audit trail, not a distributed queue.
    with LOCK:
        s,a,b=load(cid)
        if s['status'] in ('review','approved'): raise HTTPException(409,'Completed claim cannot be rerun; create a new revision.')
        if any(not d.get('confirmed') for d in s.get('documents',{}).values()):
            raise HTTPException(409,'Confirm scanned pages before comparison.')
        s.update(status='running',result=None,error=None)
        for t in s['tasks']: t.update(status='pending',elapsed_ms=None,error=None)
        event(s,'Run started','Six worker stages'); save(s)
        timers={}
        def progress(k,status,error):
            t=next(t for t in s['tasks'] if t['id']==k)
            if status=='running': timers[k]=time.perf_counter()
            t.update(status=status,error=error,elapsed_ms=None if status=='running' else round((time.perf_counter()-timers[k])*1000,2))
            event(s,k+': '+status,error or t['name']); save(s)
        try:
            s['result']=run(a,b,*s['files'],progress,scans=s.get('documents'),mappings=s.get('mappings')); s['status']='review'
            event(s,'Review required','Reconciliation ready; no coverage or payment decision made')
        except Exception as e:
            s.update(status='failed',error=str(e)); event(s,'Run failed',str(e))
        save(s); return s

class Decision(BaseModel):
    decision:Literal['accepted','rejected','needs_review']
    reviewer:str=Field(min_length=1,max_length=80)
    note:str=Field(default='',max_length=2000)
@app.post('/api/claims/{cid}/findings/{fid}/review')
def review(cid,fid,body:Decision):
    with LOCK:
        s,_,_=load(cid)
        if s['status']!='review': raise HTTPException(409,'Claim is not open for review')
        f=next((f for f in s['result']['findings'] if f['id']==fid),None)
        if not f: raise HTTPException(404,'Finding not found')
        if not body.reviewer.strip() or (body.decision!='accepted' and not body.note.strip()): raise HTTPException(400,'Reviewer and exception note required.')
        f['decision']=dict(**body.model_dump(),at=now())
        if 'supervisor' in s:
            flow = s['supervisor']
            flow.setdefault('acknowledged', {})[fid] = flow['queue'].get(fid, [])
        event(s,'Finding reviewed',f"{fid}: {body.decision} by {body.reviewer}"); save(s); return s

class Approve(BaseModel):
    reviewer:str=Field(min_length=1,max_length=80)
    note:str=Field(default='',max_length=2000)
@app.post('/api/claims/{cid}/findings/{fid}/evidence')
def review_evidence(cid, fid, ai: bool = False):
    claim, a, b = load(cid)
    if claim['status'] != 'review':
        raise HTTPException(409, 'Claim must be open for review.')
    finding = next((f for f in claim['result']['findings'] if f['id'] == fid), None)
    if not finding:
        raise HTTPException(404, 'Finding not found.')
    review = evidence.assess(finding, a, b, claim['files'],claim.get('documents'),claim.get('mappings'))
    if ai and review['citations']:
        data = evidence.model_input(review)
        if len(json.dumps(data)) > 24000:
            raise HTTPException(422, 'Evidence exceeds the AI input limit.')
        if not os.getenv('OPENAI_API_KEY'):
            raise HTTPException(503, 'Set OPENAI_API_KEY to request an AI question.')
        try:
            review['ai'] = evidence.ask(data)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
            raise HTTPException(502, 'AI evidence request failed. Previous results are unchanged.')
    with LOCK:
        current = load(cid)[0]
        if current['status'] != 'review':
            raise HTTPException(409, 'Review has closed.')
        reviews = current.setdefault('evidence_reviews', {})
        previous = reviews.get(fid, {})
        if not ai and 'ai' in previous and all(previous.get(k)==v for k,v in review.items()):
            review['ai'] = previous['ai']
        reviews[fid] = dict(at=now(), **review)
        action = 'AI evidence question' if ai and 'ai' in review else 'Evidence check'
        event(current, action, f"{fid} · {review['status']}")
        save(current)
        return current

@app.post('/api/claims/{cid}/findings/{fid}/explain')
def explain_finding(cid, fid):
    claim = load(cid)[0]
    if claim['status'] != 'review':
        raise HTTPException(409, 'Claim must be open for review.')
    finding = next((f for f in claim['result']['findings'] if f['id'] == fid), None)
    if not finding:
        raise HTTPException(404, 'Finding not found.')
    if not finding['kinds']:
        raise HTTPException(422, 'No flagged differences to explain.')
    data = explanation.inputs(finding)
    if len(json.dumps(data)) > 24000:
        raise HTTPException(422, 'Finding exceeds the AI input limit.')
    if not os.getenv('OPENAI_API_KEY'):
        raise HTTPException(503, 'Set OPENAI_API_KEY on the server to enable explanations.')
    try:
        narrative = explanation.explain(finding, data)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        raise HTTPException(502, 'Explanation failed. Previous results are unchanged.')
    with LOCK:
        current = load(cid)[0]
        if current['status'] != 'review':
            raise HTTPException(409, 'Review has closed.')
        current.setdefault('explanations', {})[fid] = dict(model=semantic.MODEL, at=now(), **narrative)
        event(current, 'AI explanation', f'{semantic.MODEL} explained {fid}')
        save(current)
        return current

@app.post('/api/claims/{cid}/suggest')
def suggest(cid):
    s = load(cid)[0]
    if s['status'] != 'review':
        raise HTTPException(409, 'Claim must be open for review.')
    try:
        pairs = semantic.candidates(s['result']['findings'])
    except ValueError:
        raise HTTPException(422, 'AI review supports up to 40 candidate pairs.')
    if not pairs:
        raise HTTPException(422, 'No unmatched pairs share a section and unit.')
    if len(json.dumps(pairs)) > 24000:
        raise HTTPException(422, 'Candidate descriptions exceed the AI input limit.')
    if not os.getenv('OPENAI_API_KEY'):
        raise HTTPException(503, 'Set OPENAI_API_KEY on the server to enable suggestions.')
    try:
        matches = semantic.suggest(pairs)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        raise HTTPException(502, 'AI review failed. Existing findings are unchanged.')
    with LOCK:
        current = load(cid)[0]
        if current['status'] != 'review':
            raise HTTPException(409, 'Review has closed.')
        current['semantic'] = dict(model=semantic.MODEL, at=now(), matches=matches,
                                   candidates=len(pairs))
        event(current, 'AI suggestions', f'{semantic.MODEL} proposed {len(matches)} of {len(pairs)} pairs')
        save(current)
        return current


@app.post('/api/claims/{cid}/scope')
def review_scope(cid):
    claim = load(cid)[0]
    if claim['status'] != 'review':
        raise HTTPException(409, 'Claim must be open for review.')
    groups = scope.sections(claim['result']['findings'])
    if not groups:
        raise HTTPException(422, 'Scope review requires recognized shingle installation or removal items.')
    if len(json.dumps(groups)) > 24000:
        raise HTTPException(422, 'Roofing items exceed the AI input limit.')
    if not os.getenv('OPENAI_API_KEY'):
        raise HTTPException(503, 'Set OPENAI_API_KEY on the server to enable scope review.')
    try:
        checks = scope.analyze(groups)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        raise HTTPException(502, 'Scope review failed. Previous results are unchanged.')
    with LOCK:
        current = load(cid)[0]
        if current['status'] != 'review':
            raise HTTPException(409, 'Review has closed.')
        current['scope_review'] = dict(model=semantic.MODEL, at=now(), checks=checks,
                                       sections=len(groups))
        event(current, 'AI scope review', f'{semantic.MODEL} suggested {len(checks)} checks across {len(groups)} sections')
        save(current)
        return current

@app.post('/api/claims/{cid}/approve')
def approve(cid,body:Approve):
    with LOCK:
        s,_,_=load(cid)
        if s['status']!='review' or not s['result']['verification']['passed']: raise HTTPException(409,'Verification and open review required.')
        if not body.reviewer.strip(): raise HTTPException(400,'Reviewer required.')
        flow = s.get('supervisor')
        if cid in SUPERVISING or (flow and flow['phase'] != 'review'):
            raise HTTPException(409,'Finish or resume supervision first.')
        if flow and (flow.get('recheck') or any(f['id'] in flow['queue'] and not f['decision'] for f in s['result']['findings'])):
            raise HTTPException(409,'Review all supervisor referrals first.')
        if any(f['review_required'] and (not f['decision'] or f['decision']['decision']=='needs_review') for f in s['result']['findings']): raise HTTPException(409,'Resolve every flagged finding first.')
        if any(f['decision'] and f['decision']['decision']=='needs_review' for f in s['result']['findings']): raise HTTPException(409,'Open exception remains.')
        s['status']='approved'; s['approval']=dict(**body.model_dump(),at=now())
        if flow:
            flow['phase'] = 'approved'
        event(s,'Report approved',f'{body.reviewer}: {body.note}'); save(s); return s

@app.post('/api/claims/{cid}/supplement')
def draft_supplement(cid, ai: bool = False):
    claim, a, b = load(cid)
    if claim['status'] != 'approved' or 'supplement' in claim:
        raise HTTPException(409, 'An approved report without an existing supplement is required.')
    try:
        draft, data = supplement.prepare(claim, a, b)
    except ValueError:
        raise HTTPException(409, 'A positive accepted net and reproducible source evidence are required.')
    if ai:
        if not os.getenv('OPENAI_API_KEY'):
            raise HTTPException(503, 'Set OPENAI_API_KEY or use the local template.')
        if len(json.dumps(data)) > 24000:
            raise HTTPException(422, 'Use the local template for this many items.')
        try:
            draft['body'] = supplement.draft_body(data)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
            raise HTTPException(502, 'AI drafting failed. Try the local template.')
    with LOCK:
        current = load(cid)[0]
        if current != claim:
            raise HTTPException(409, 'Report changed. Reload before drafting.')
        source = semantic.MODEL if ai else 'Local template'
        current['supplement'] = dict(**draft, version=1, source=source, status='draft', at=now())
        if 'supervisor' in current:
            current['supervisor']['phase'] = 'draft'
        event(current, 'Supplement drafted', source)
        save(current)
        return current


def open_draft(claim, version):
    draft = claim.get('supplement')
    if not draft or draft['status'] != 'draft' or draft['version'] != version:
        raise HTTPException(409, 'Draft unavailable or changed. Reload the claim.')
    return draft


@app.post('/api/claims/{cid}/supplement/edit')
def edit_supplement(cid, edit: supplement.Edit):
    if not 1 <= len(edit.body.strip()) <= 5000:
        raise HTTPException(422, 'Enter up to 5,000 characters.')
    with LOCK:
        state = load(cid)[0]
        draft = open_draft(state, edit.version)
        draft.update(body=edit.body.strip(), version=edit.version+1, at=now())
        event(state, 'Supplement edited', f"Version {draft['version']}")
        save(state)
        return state


@app.post('/api/claims/{cid}/supplement/approve')
def approve_supplement(cid, approval: supplement.Approval):
    reviewer = approval.reviewer.strip()
    if not 1 <= len(reviewer) <= 80 or not reviewer.isprintable():
        raise HTTPException(422, 'Enter a reviewer name.')
    with LOCK:
        state = load(cid)[0]
        draft = open_draft(state, approval.version)
        draft.update(status='approved', reviewer=reviewer, approved_at=now())
        if 'supervisor' in state:
            state['supervisor']['phase'] = 'complete'
        event(state, 'Supplement approved', f"Version {approval.version} by {reviewer}")
        save(state)
        return state


@app.get('/api/claims/{cid}/supplement')
def download_supplement(cid):
    draft = load(cid)[0].get('supplement')
    if not draft or draft['status'] != 'approved':
        raise HTTPException(409, 'Approve the supplement before download.')
    letter = '\n\n'.join(draft[k] for k in ('heading','body','schedule','closing'))
    return Response(letter+'\n', media_type='text/plain',
                    headers={'Content-Disposition':f'attachment; filename="{cid}-supplement.txt"'})

# Single-process ownership. Persistent jobs allow explicit resume after a restart.
SUPERVISING = set()


@app.post('/api/claims/{cid}/supervise')
def supervise(cid, ai: bool = False):
    with LOCK:
        if cid in SUPERVISING:
            raise HTTPException(409, 'Supervisor already running.')
        state = load(cid)[0]
        if ai and not os.getenv('OPENAI_API_KEY'):
            raise HTTPException(503, 'Configure OPENAI_API_KEY or run locally.')
        SUPERVISING.add(cid)
    try:
        if state['status'] in ('ready','running','failed'):
            state = execute(cid)
            if state['status'] != 'review':
                return state
        if state['status'] == 'approved':
            if state.get('supplement'):
                return state
            net = sum(f['delta_cents'] for f in state['result']['findings']
                      if (f['decision'] or {}).get('decision') == 'accepted')
            if net <= 0:
                return state
            return draft_supplement(cid, ai)

        with LOCK:
            state, a, b = load(cid)
            flow = state.setdefault('supervisor', dict(jobs={}, queue={}))
            flow['phase'] = 'screening'
            event(state, 'Supervisor started', 'AI enabled' if ai else 'Local checks only')
            save(state)
        try:
            reviews, screening = supervisor.screen(state, a, b)
        except ValueError:
            reviews = {f['id']:evidence.unverified() for f in state['result']['findings']}
            screening = dict(pairs=0, sections=0)
        with LOCK:
            state = load(cid)[0]
            flow = state['supervisor']
            flow['screening'] = screening
            existing = state.setdefault('evidence_reviews', {})
            for fid, review in reviews.items():
                if not all(existing.get(fid,{}).get(k)==v for k,v in review.items()):
                    existing[fid] = dict(at=now(), **review)
            unsafe = any(r['status']=='unverified' for r in reviews.values())
            jobs = flow['jobs']
            pending = dict(supervisor.plan(state))
            for key in list(jobs):
                if key not in pending:
                    jobs[key]['status'] = 'complete'
                elif jobs[key]['status']=='running':
                    jobs[key]['status'] = 'interrupted'
            flow['phase'] = 'analysis'
            supervisor.route(state)
            save(state)

        # Only explicit AI requests can spend a batch. No automatic retries.
        batch = sorted(pending, key=lambda name: jobs.get(name, {}).get('attempts', 0))
        for name in (batch[:8] if ai and not unsafe else []):
            ids = pending[name]
            with LOCK:
                state = load(cid)[0]
                jobs = state['supervisor']['jobs']
                attempts = jobs.get(name, {}).get('attempts',0)+1
                jobs[name] = dict(status='running', findings=ids, attempts=attempts)
                save(state)
            try:
                if name == 'matching':
                    suggest(cid)
                elif name == 'scope':
                    review_scope(cid)
                else:
                    explain_finding(cid, ids[0])
                status = 'complete'
            except HTTPException:
                status = 'failed'
            with LOCK:
                state = load(cid)[0]
                state['supervisor']['jobs'][name]['status'] = status
                event(state, 'Supervisor task', f'{name} · {status}')
                supervisor.route(state)
                save(state)
        with LOCK:
            state = load(cid)[0]
            flow = state['supervisor']
            supervisor.route(state)
            flow.update(phase='review', unsafe=unsafe, at=now())
            event(state, 'Supervisor paused', f"{len(flow['queue'])} findings routed to review")
            save(state)
            return state
    finally:
        with LOCK:
            SUPERVISING.discard(cid)


@app.get('/api/claims/{cid}/report')
def report(cid):
    s,_,_=load(cid)
    if not s['result']: raise HTTPException(409,'Run comparison first')
    return Response(json.dumps(s,indent=2),media_type='application/json',headers={'Content-Disposition':f'attachment; filename="{cid}-reconciliation.json"'})

@app.get('/api/claims/{cid}/csv')
def export_csv(cid):
    s,_,_=load(cid)
    if not s['result']: raise HTTPException(409,'Run comparison first')
    output=io.StringIO(); w=csv.writer(output)
    def safe(v): return "'"+v if isinstance(v,str) and v[:1] in ('=','+','-','@','\t','\r') else v
    w.writerow(['Claim','Report status','Finding','Section','Unit','Code','Carrier USD','Contractor USD','Delta USD','Quantity USD','Price USD','Scope USD','Flags','Evidence references','Decision','Reviewer note'])
    for f in s['result']['findings']:
        dec=f['decision'] or {}; evidence='; '.join(f"{r['evidence']['side']} row {r['evidence']['line']}" if r['evidence'].get('format') in ('csv','xlsx') else f"{r['evidence']['side']} p{r['evidence']['page']} l{r['evidence']['line']}" for r in f['left']+f['right'])
        amounts=[money(f[k]) for k in ('left_cents','right_cents','delta_cents','quantity_cents','price_cents','scope_cents')]
        # Guard free text against spreadsheet formulas; leave numeric columns untouched so credits stay negative numbers.
        w.writerow([safe(x) for x in [cid,s['status'],f['id'],*f['key']]]+amounts+[safe(x) for x in [', '.join(f['kinds']),evidence,dec.get('decision','pending'),dec.get('note','')]])
    return Response(output.getvalue(),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="{cid}.csv"'})

@app.get('/api/evals/latest')
def latest_eval():
    with closing(connect()) as c:
        row=c.execute('SELECT result FROM eval_runs ORDER BY id DESC LIMIT 1').fetchone()
    return json.loads(row[0]) if row else None

@app.post('/api/evals')
def evaluate():
    results=[]
    for i,(title,a,b,delta,groups,kinds) in enumerate(CASES,1):
        start=time.perf_counter()
        try:
            r=run(*sample(i),'carrier.pdf','contractor.pdf')
            actual=r['totals']['delta_cents']; actual_kinds=sorted(set(k for f in r['findings'] for k in f['kinds']))
            checks={'Extraction row count':len(r['left_rows'])==len(a) and len(r['right_rows'])==len(b),'Delta':actual==delta,'Group count':len(r['findings'])==groups,'Discrepancy flags':actual_kinds==sorted(kinds),'Verification':r['verification']['passed']}
            results.append(dict(id=i,title=title,passed=all(checks.values()),expected_delta=delta,actual_delta=actual,expected_kinds=kinds,actual_kinds=actual_kinds,checks=checks,ms=round((time.perf_counter()-start)*1000,2)))
        except Exception as e: results.append(dict(id=i,title=title,passed=False,error=str(e)))
    report=dict(results=results,passed=sum(x['passed'] for x in results),total=len(results),run_at=now(),scope='Synthetic cases only; not a real-world accuracy measurement.')
    with closing(connect()) as c,c:
        c.execute('INSERT INTO eval_runs(result) VALUES (?)',(json.dumps(report),))
    return report

dist=ROOT/'frontend'/'dist'
if dist.exists(): app.mount('/',StaticFiles(directory=dist,html=True),name='frontend')

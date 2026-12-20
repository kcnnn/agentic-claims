"""Deterministic, independently callable worker stages. No model calls."""
from collections import defaultdict, Counter
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from pypdf import PdfReader
import re, hashlib
from . import tables

D = Decimal
def cents(n): return int((D(n)*100).quantize(D('1'), rounding=ROUND_HALF_UP))
def money(n): return f'{D(n)/100:.2f}'
def normalize(s): return ' '.join(re.findall(r'[a-z0-9]+', s.lower()))
ALIASES = {
    'laminated composition shingles':'SHINGLE','architectural asphalt shingles':'SHINGLE',
    'asphalt architectural shingles':'SHINGLE','remove composition shingles':'TEAROFF',
    'tear off asphalt shingles':'TEAROFF','synthetic underlayment':'UNDERLAY',
    'roofing underlayment synthetic':'UNDERLAY','drip edge metal':'DRIP',
    'metal drip edge':'DRIP','ridge cap shingles':'RIDGE','starter course':'STARTER',
    'pipe jack flashing':'PIPE','roof vent':'VENT','ice water barrier':'ICE',
}
KNOWN = set(ALIASES.values())
def canonical(row):
    # Code-first, only map a different code via a curated description alias.
    code = row['code'].upper()
    return (normalize(row['section']), row['unit'].upper(), code if code in KNOWN else ALIASES.get(normalize(row['description']),code))

class ParseError(ValueError): pass


class UnsupportedLayout(ParseError):
    """A local format limitation eligible for explicit vision fallback."""


AMOUNT=re.compile(r'\$\s?\d[\d,]*(?:\.\d{2})?\b|\b\d[\d,]*\.\d{2}\b')
def row_like(line):
    """Looks like a line item but is not the exact supported format (wrong case, missing spacing or prefix)."""
    head=line.split('|')[0].strip().lower()
    return '|' in line and (head=='line' or head.startswith('line item') or len(line.split('|'))>=9)


HIDDEN_ROW=re.compile(r'LINE\s*(ITEM\s*TOTAL)?\s*\|',re.I)
def page_text(page):
    """Return (text, hidden_text). Hidden = white or near-white fill, invisible render mode (3, 7), font under 1pt,
    or placed outside the page box. Tracks device-colour operators and q/Q only; other colour spaces count as visible."""
    st=dict(white=False,tr=0); stack=[]; hidden=[]
    w=float(page.mediabox.width); h=float(page.mediabox.height); x0=float(page.mediabox.left); y0=float(page.mediabox.bottom)
    def nums(a):
        try: return [float(v) for v in a]
        except (TypeError,ValueError): return None
    def op(operator,args,cm,tm):
        o=operator.decode('latin-1') if isinstance(operator,bytes) else str(operator)
        if o=='q': stack.append(dict(st))
        elif o=='Q' and stack: st.update(stack.pop())
        elif o=='Tr' and args:
            n=nums(args[:1]); st['tr']=int(n[0]) if n else 0
        elif o in ('g','rg','k','sc','scn'):
            n=nums(args)
            if n: st['white']=(all(v<=0.02 for v in n) if (o=='k' or (o in('sc','scn') and len(n)==4)) else all(v>=0.98 for v in n)) and len(n) in (1,3,4)
    def text(t,cm,tm,font,size):
        if not t.strip(): return
        x=tm[4]*cm[0]+tm[5]*cm[2]+cm[4]; y=tm[4]*cm[1]+tm[5]*cm[3]+cm[5]
        off=x<x0-5 or x>x0+w+5 or y<y0-5 or y>y0+h+5
        if st['white'] or st['tr'] in (3,7) or (size is not None and abs(size)<1) or off: hidden.append(t)
    return (page.extract_text(visitor_operand_before=op,visitor_text=text) or ''),''.join(hidden)

def extract_with_coverage(data, side, filename, *, columns=None, preview=False):
    if len(data)>10*1024*1024: raise ParseError('Limit: 10 MB per estimate.')
    if not data.startswith(b'%PDF-'):
        try:
            kind = tables.file_type(filename,data)
        except ValueError as exc:
            raise ParseError('Use a text PDF, UTF-8 CSV or Excel .xlsx file.') from exc
        from .sheetcheck import agrees
        parsed = tables.parse(data,side,filename,kind,columns=columns,preview=preview)
        if preview:
            return parsed
        rows,coverage = parsed
        try:
            confirmed = agrees(data,kind,rows,side,columns)
        except Exception as exc:
            raise ParseError('Independent spreadsheet reader could not confirm the source.') from exc
        if not confirmed:
            raise ParseError('Independent spreadsheet reader disagrees. Check the source rows and subtotal.')
        coverage['row_check'] = 'confirmed'
        return rows,coverage
    try:
        reader=PdfReader(BytesIO(data))
        if reader.is_encrypted: raise ParseError('Encrypted PDFs are unsupported.')
        if len(reader.pages)>50: raise ParseError('Limit: 50 pages per PDF.')
        rows=[]; declared=[]; seen=set(); digest=hashlib.sha256(data).hexdigest()
        cov=dict(pages=len(reader.pages),hidden_text_chars=0,text_lines=0,row_lines=0,total_lines=0,ignored_lines=0,ignored_with_amounts=[])
        texts = [page_text(page) for page in reader.pages]
        if not any(re.search(r'^\s*LINE \|', body, re.M) for body,_ in texts):
            if any(hidden.strip() for _,hidden in texts):
                raise ParseError('Hidden text in a table PDF. Check the document and export a visible CSV.')
            if not texts or any(not body.strip() for body,_ in texts):
                raise UnsupportedLayout('No readable text on one or more pages. Export a text PDF or CSV.')
            pages = [body if '|' in body else page.extract_text(extraction_mode='layout')
                     for page,(body,_) in zip(reader.pages,texts)]
            return tables.parse(data,side,filename,'pdf',pages,columns=columns,preview=preview)
        if preview or columns is not None:
            raise ParseError('This PDF has fixed LINE records. Run comparison directly.')
        for page_idx,(body,hidden) in enumerate(texts,1):
            cov['hidden_text_chars']+=len(hidden.strip())
            if HIDDEN_ROW.search(hidden): raise ParseError(f'Hidden text on page {page_idx} contains line-item markers; a reviewer would not see it. Refusing.')
            for line_idx,line in enumerate(body.splitlines(),1):
                line=line.strip()
                if line: cov['text_lines']+=1
                if line.startswith('LINE |'):
                    cov['row_lines']+=1
                    parts=[p.strip() for p in line.split('|')]
                    if len(parts)!=9: raise ParseError(f'Malformed row on page {page_idx}, line {line_idx}.')
                    _,rid,section,code,desc,qty,unit,rate,total=parts
                    if not all([rid,section,code,desc,unit]) or rid in seen: raise ParseError('Empty or duplicate line ID.')
                    q=D(qty); p=D(rate.replace('$','').replace(',','')); t=D(total.replace('$','').replace(',',''))
                    if not all(x.is_finite() and x>=0 and x<=D('100000000') for x in [q,p,t]) or q==0: raise ParseError('Invalid numeric field.')
                    if cents(q*p)!=cents(t): raise ParseError(f'Line {rid}: source arithmetic mismatch.')
                    seen.add(rid)
                    rows.append(dict(id=f'{side}-{rid}',section=section,code=code,description=desc,quantity=str(q),unit=unit.upper(),rate=str(p),amount_cents=cents(t),
                                     evidence=dict(side=side,file=filename,page=page_idx,line=line_idx,raw=line,sha256=digest)))
                elif line.startswith('LINE ITEM TOTAL |'):
                    cov['total_lines']+=1
                    declared.append(cents(D(line.split('|')[1].strip().replace('$','').replace(',',''))))
                elif line:
                    if row_like(line): raise ParseError(f'Row-like line not in the supported format on page {page_idx}, line {line_idx}; refusing to skip it.')
                    cov['ignored_lines']+=1
                    if AMOUNT.search(line) and len(cov['ignored_with_amounts'])<20:
                        cov['ignored_with_amounts'].append(dict(page=page_idx,line=line_idx,raw=line[:200]))
        if not rows: raise ParseError('No supported line items found. Use included text-based sample PDFs; OCR and arbitrary carrier formats are not supported.')
        if len(declared)!=1 or sum(r['amount_cents'] for r in rows)!=declared[0]:
            raise ParseError('Missing or inconsistent declared line-item subtotal; incomplete extraction cannot proceed.')
        cov['parsed_rows']=len(rows)
        return rows,cov
    except ParseError: raise
    except Exception as exc: raise ParseError('PDF could not be parsed safely; check format and numeric fields.') from exc

def extract(data, side, filename): return extract_with_coverage(data, side, filename)[0]

def match(left,right):
    a,b=defaultdict(list),defaultdict(list)
    for r in left: a[canonical(r)].append(r)
    for r in right: b[canonical(r)].append(r)
    out=[]
    for i,key in enumerate(sorted(a.keys()|b.keys()),1):
        A,B=a[key],b[key]
        # Different descriptions with same unknown code can be ambiguous; flag for review.
        method='unmatched'
        if A and B:
            method='code' if {r['code'] for r in A}=={r['code'] for r in B} else 'curated alias'
            if len(A)>1 or len(B)>1: method+=' / grouped'
        out.append(dict(id=f'F{i:03}',key=list(key),left=A,right=B,method=method))
    return out

def analyze_scope(groups):
    for g in groups:
        a,b=g['left'],g['right']
        g['quantity_left']=str(sum((D(r['quantity']) for r in a),D(0)))
        g['quantity_right']=str(sum((D(r['quantity']) for r in b),D(0)))
        g['scope']='contractor only' if not a else 'carrier only' if not b else 'matched'
        g['grouped']=len(a)>1 or len(b)>1
    return groups

def analyze_price(groups):
    for g in groups:
        a,b=g['left'],g['right']; A=sum(r['amount_cents'] for r in a); B=sum(r['amount_cents'] for r in b)
        qa,qb=D(g['quantity_left']),D(g['quantity_right'])
        delta=B-A; qty=price=scope=0
        if a and b:
            # Weighted effective rate in cents per unit; allocate residual to pricing.
            ra=sum((D(r['quantity'])*D(r['rate']) for r in a),D(0))/qa
            rb=sum((D(r['quantity'])*D(r['rate']) for r in b),D(0))/qb
            qty=delta if ra==rb else cents((qb-qa)*ra)
            price=delta-qty
        else: scope=delta
        kinds=[]
        if not a or not b: kinds.append('scope')
        if a and b and qa!=qb: kinds.append('quantity')
        if a and b and ra!=rb: kinds.append('pricing')
        if g['grouped']: kinds.append('grouped')
        if 'alias' in g['method']: kinds.append('alias')
        if a and b and {normalize(r['description']) for r in a}!={normalize(r['description']) for r in b} and 'alias' not in g['method']: kinds.append('description review')
        g.update(left_cents=A,right_cents=B,delta_cents=delta,quantity_cents=qty,price_cents=price,scope_cents=scope,kinds=kinds,
                 review_required=bool(kinds) or bool(delta),decision=None)
    return groups

def verify(left,right,groups,coverage=None):
    a=[r for g in groups for r in g['left']]; b=[r for g in groups for r in g['right']]
    checks={
      'All extracted rows assigned exactly once':Counter(r['id'] for r in a)==Counter(r['id'] for r in left) and Counter(r['id'] for r in b)==Counter(r['id'] for r in right),
      'Source evidence retained':all(r['evidence']['raw'] and r['evidence']['page']>=1 and len(r['evidence']['sha256'])==64 for r in a+b),
      'Attribution reconciles per finding':all(g['delta_cents']==g['quantity_cents']+g['price_cents']+g['scope_cents']==g['right_cents']-g['left_cents'] for g in groups),
      'Combined delta reconciles':sum(g['delta_cents'] for g in groups)==sum(r['amount_cents'] for r in right)-sum(r['amount_cents'] for r in left),
      'Source rows recompute':all(cents(D(r['quantity'])*D(r['rate']))==r['amount_cents'] for r in a+b),
    }
    if coverage is not None:
        checks['No skipped text carries amounts']=not any(c['ignored_with_amounts'] for c in coverage.values())
    return dict(checks=checks,passed=all(checks.values()))

STAGES=[
 ('extract','Extraction','Reads supported estimate rows and captures source lines'),
 ('match','Matching','Exact codes, curated aliases and section/unit-aware grouping'),
 ('scope','Scope analysis','Identifies missing items and quantity differences'),
 ('price','Pricing analysis','Integer-cent arithmetic and discrepancy attribution'),
 ('verify','Verification','Checks row conservation, arithmetic and evidence'),
 ('report','Reporting','Builds the structured reconciliation for review'),
]
def run(left_bytes,right_bytes,left_name,right_name,progress=lambda *args:None, *, scans=None, mappings=None):
    def stage(k,fn):
        progress(k,'running',None)
        try:
            result=fn()
        except Exception as e:
            progress(k,'failed',str(e)); raise
        progress(k,'complete',None); return result
    def read():
        def source(key,data,side,name):
            if scans and key in scans:
                from .documents import reviewed
                return reviewed(data,side,name,scans[key])
            return extract_with_coverage(data,side,name,columns=(mappings or {}).get(key))
        l,lc=source('carrier',left_bytes,'A',left_name)
        r,rc=source('contractor',right_bytes,'B',right_name)
        return l,r,dict(carrier=lc,contractor=rc)
    left,right,coverage=stage('extract',read)
    groups=stage('match',lambda:match(left,right))
    stage('scope',lambda:analyze_scope(groups)); stage('price',lambda:analyze_price(groups))
    verification=stage('verify',lambda:verify(left,right,groups,coverage))
    def report():
        if not verification['passed']: raise ValueError('Verification failed; human investigation required.')
        A=sum(r['amount_cents'] for r in left); B=sum(r['amount_cents'] for r in right)
        return dict(left_rows=left,right_rows=right,findings=groups,verification=verification,coverage=coverage,
                    totals=dict(carrier_cents=A,contractor_cents=B,delta_cents=B-A,
                    quantity_cents=sum(g['quantity_cents'] for g in groups),pricing_cents=sum(g['price_cents'] for g in groups),scope_cents=sum(g['scope_cents'] for g in groups)))
    return stage('report',report)

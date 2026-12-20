import React,{useState,useEffect} from 'react';
import {createRoot} from 'react-dom/client';
import './styles.css';
import Documents,{DocumentUsage} from './Documents.jsx';
import ColumnMap from './ColumnMap.jsx';
const money=n=>new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format((n||0)/100);
const statusLabel={ready:'Ready to run',running:'Processing',review:'Needs review',approved:'Report approved',failed:'Failed',complete:'Complete',pending:'Queued'};
async function api(path,opts={}){const r=await fetch('/api'+path,opts);if(!r.ok){let x;try{x=await r.json()}catch{}throw Error(typeof x?.detail==='string'?x.detail:'Request failed ('+r.status+')')}return r.json()}
const post=(path,body)=>api(path,{method:'POST',...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
function locationLabel(e){
 return ['csv','xlsx'].includes(e.format)?'row '+e.line:'page '+e.page+' · line '+e.line
}
function Badge({value}){return <span className={'badge '+value}><i/>{statusLabel[value]||value}</span>}
function App(){
 const [claims,setClaims]=useState([]),[samples,setSamples]=useState([]),[selected,setSelected]=useState(null),[view,setView]=useState('claims'),[tab,setTab]=useState('findings'),[dialog,setDialog]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[evals,setEvals]=useState(null),[reviewer,setReviewer]=useState('Demo reviewer'),[filter,setFilter]=useState('all'),[note,setNote]=useState(''),[choice,setChoice]=useState('accepted'),[sampleId,setSampleId]=useState('20');
 const [detail,setDetail]=useState(null),[loading,setLoading]=useState(true)
 const [loadError,setLoadError]=useState(''),[retry,setRetry]=useState(0)
 const claim=detail?.id===selected?detail:null, result=claim?.result, totals=result?.totals
 function update(c){
   const {id,title,status,created,_v:version}=c
   setDetail(old=>old?.id===id && old._v>version?old:c)
   setClaims(old=>{
     const summary={id,title,status,created,version}
     if(!old.some(x=>x.id===id)) return [summary,...old]
     return old.map(x=>x.id===id && x.version<=version?summary:x)
   })
 }
 useEffect(()=>{
   const controller=new AbortController()
   const opts={signal:controller.signal}
   setLoadError('')
   if(!selected){
     setLoading(true)
     api('/claims?summary=true',opts).then(rows=>{
       if(controller.signal.aborted) return
       setClaims(rows)
       setSelected(rows[0]?.id||null)
     }).catch(e=>{if(!controller.signal.aborted)setLoadError(e.message)})
       .finally(()=>{if(!controller.signal.aborted)setLoading(false)})
   }else if(!claim){
     api('/claims/'+selected,opts).then(c=>{if(!controller.signal.aborted)update(c)})
       .catch(e=>{if(!controller.signal.aborted)setLoadError(e.message)})
   }
   return ()=>controller.abort()
 },[selected,retry])
 useEffect(()=>{api('/samples').then(setSamples).catch(e=>setError(e.message));api('/evals/latest').then(setEvals).catch(e=>setError(e.message))},[])
 useEffect(()=>{if(!busy||!selected)return;let active=true;const id=setInterval(()=>api('/claims/'+selected).then(c=>{if(active)update(c)}).catch(()=>{}),500);return()=>{active=false;clearInterval(id)}},[busy,selected]);
 async function action(fn){setBusy(true);setError('');try{await fn()}catch(e){setError(e.message)}finally{setBusy(false)}}
 function open(c,fetchDetail=false){
   if(fetchDetail){
     setDetail(null)
     if(c.id===selected)setRetry(n=>n+1)
   }
   setError('')
   setLoadError('')
   setEditingScans({})
   setSelected(c.id)
   setView('claims')
   setTab('findings')
   setFilter('all')
 }
 async function loadSample(){await action(async()=>{const c=await post('/samples/'+sampleId);update(c);open(c);setDialog(null)})}
 async function upload(e){e.preventDefault();let body=new FormData(e.currentTarget);await action(async()=>{const c=await api('/claims',{method:'POST',body});update(c);open(c);setDialog(null)})}
 async function documentAction(path,body){
   setBusy(true)
   setError('')
   try{
     const response=await post(path,body)
     if(response.id)update(response)
     return response
   }finally{setBusy(false)}
 }
 const [editingScans,setEditingScans]=useState({})
 const awaitingOCR=Object.values(editingScans).some(Boolean)||Object.values(claim?.documents||{}).some(d=>!d.confirmed)
 async function runClaim(){setTab('findings');await action(async()=>update(await post('/claims/'+selected+'/run')))}
 const requiresReview=f=>f.review_required||!!claim.supervisor?.queue[f.id]
 const flagged=result?.findings.filter(requiresReview)||[];
 const outstanding=result?.findings.filter(f=>claim.supervisor?.recheck?.includes(f.id)||f.decision?.decision==='needs_review'||(requiresReview(f)&&!f.decision))||[];
 const visible=result?.findings.filter(f=>filter==='all'||(filter==='flagged'&&requiresReview(f))||(filter==='open'&&(claim.supervisor?.recheck?.includes(f.id)||f.decision?.decision==='needs_review'||(requiresReview(f)&&!f.decision))))||[];
 function openFinding(f){setError('');setNote(f.decision?.note||'');setChoice(f.decision?.decision||'accepted');setDialog({type:'finding',finding:f})}
 async function submitReview(e){e.preventDefault();await action(async()=>{update(await post('/claims/'+selected+'/findings/'+dialog.finding.id+'/review',{decision:choice,reviewer,note}));setDialog(null)})}
 async function approve(e){e.preventDefault();await action(async()=>{update(await post('/claims/'+selected+'/approve',{reviewer,note}));setDialog(null)})}
 return <div className="shell">
 <aside><div className="brand"><div className="mark">◈</div><div>CLAIMS<span> OPERATIONS</span><small>AGENTIC WORKBENCH</small></div></div>
 <div className="nav-label">WORKSPACE</div>
 {['claims','evaluations','architecture'].map((v,i)=><button key={v} className={'nav '+(v===view?'active':'')} onClick={()=>{setView(v);setError('')}}><span>{['▤','◎','◈'][i]}</span>{['Claim workspace','Evaluations','Worker registry'][i]}</button>)}
 <div className="nav-label">DEPARTMENT</div><div className="dept"><b>Estimate reconciliation</b><small>6 deterministic workers</small><span className="online">● Operational</span></div>
 <div className="sidebar-bottom"><div className="local">● Local prototype</div><small>External AI is optional.<br/>Use synthetic data only.</small></div></aside>
 <main>
 <header><div><div className="eyebrow">PROPERTY CLAIMS / {view.toUpperCase()}</div><h1>{view==='claims'?'Claim workspace':view==='evaluations'?'Evaluation center':'Worker registry'}</h1></div><div className="header-actions">{view==='claims'?<><button disabled={loading||busy} className="secondary" onClick={()=>setDialog({type:'sample'})}>Load sample</button><button disabled={loading||busy} className="primary" onClick={()=>setDialog({type:'upload'})}>＋ New claim</button></>:view==='evaluations'?<button className="primary" disabled={busy} onClick={()=>action(async()=>setEvals(await post('/evals')))}>{busy?'Running…':'▶ Run 20 cases'}</button>:null}</div></header>
 {error&&<div className="error" role="alert">{error}<button onClick={()=>setError('')}>×</button></div>}
 {view==='claims'&&<>
 <div className="metrics"><Metric label="Total claims" value={claims.length} detail="Persisted locally"/><Metric label="Awaiting review" value={claims.filter(c=>c.status==='review').length} detail="Human decision required"/><Metric label="Approved reports" value={claims.filter(c=>c.status==='approved').length} detail="Not payment authorization"/><Metric label="Worker stages" value="6" detail="Deterministic comparison"/></div>
 <div className="workspace"><section className="panel queue"><div className="panel-heading"><h2>Claim queue</h2><span className="count">{claims.length}</span></div>{loading?<div className="empty small">Loading claims…</div>:loadError&&!selected?null:claims.length===0?<div className="empty small">No claims yet. Load a synthetic sample to get started.</div>:claims.map(c=><button key={c.id} disabled={busy} className={'claim-row '+(c.id===selected?'selected':'')} onClick={()=>open(c,true)}><small>{c.id}</small><b>{c.title}</b><Badge value={c.status}/></button>)}</section>
 <section className="panel detail">{loadError?<div role="alert" className="empty">Could not load {selected||'claims'} · {loadError} <button className="secondary" onClick={()=>setRetry(n=>n+1)}>Retry</button></div>:loading||(selected&&!claim)?<div role="status" className="empty">Loading claim details…</div>:!claim?<div className="empty"><div className="empty-icon">▤</div><h2>Start your first reconciliation</h2><p>Load a benchmark case or upload two estimates in PDF, CSV or Excel format.</p><button className="primary" onClick={()=>setDialog({type:'sample'})}>Load sample case</button></div>:<>
 <div className="claim-header"><div><div className="eyebrow">{claim.id}</div><h2>{claim.title}</h2><Badge value={claim.status}/></div><div className="stack-actions">{['ready','failed','running'].includes(claim.status)&&<button className="primary" disabled={busy||awaitingOCR} onClick={runClaim}>{busy?'Processing…':'▶ Run comparison'}</button>}{result&&<><a className="secondary" href={'/api/claims/'+selected+'/csv'}>CSV</a><a className="secondary" href={'/api/claims/'+selected+'/report'}>JSON</a></>}</div></div>
 <div className="sources">{claim.files.map((f,i)=><a key={i} href={'/api/claims/'+selected+'/source/'+(i?'contractor':'carrier')}><span className="file-icon">{f.split('.').pop().toUpperCase()}</span><div><small>{i?'CONTRACTOR ESTIMATE':'CARRIER ESTIMATE'}</small><b>{f}</b></div><span>↗</span></a>)}</div>
 {['ready','failed'].includes(claim.status)&&<div className="map-tools">
   {['carrier','contractor'].map(side=>!claim.documents?.[side]&&<button key={side} disabled={busy} className="secondary" onClick={()=>setDialog({type:'mapping',side})}>
     {claim.mappings?.[side]?'Edit':'Map'} {side} columns
   </button>)}
 </div>}
 <DocumentUsage usage={claim.document_usage}/>
 <Documents post={post} key={claim.id} claim={claim} busy={busy} send={documentAction} onEditing={(side,active)=>setEditingScans(old=>({...old,[side]:active}))}/>
 {result?.coverage && Object.values(result.coverage).some(c=>c.format) && <div className="import-guide">
   <b>Manual source review required</b>
   <p>{Object.entries(result.coverage).map(([side,c])=>side+' · '+c.parsed_rows+' rows'+(c.row_check?' independently checked':c.format==='vision'?' reviewed vision draft':c.format==='ocr'?' transcribed from scan':'')).join(' / ')}</p>
   <p>Spreadsheet checks confirm individual rows. Verify the comparison against both original files before approving.</p>
 </div>}
 {claim.error&&<div className="error">{claim.error}</div>}
 <div className="tasks">{claim.tasks.map((t,i)=><div className={'task '+t.status} key={t.id}><span className="task-number">{t.status==='complete'?'✓':i+1}</span><div><b>{t.name}</b><small>{statusLabel[t.status]||t.status}{t.elapsed_ms!=null?' · '+t.elapsed_ms+' ms':''}</small></div></div>)}</div>
 {claim && <Supervisor claim={claim} busy={busy||awaitingOCR} onReview={openFinding} onRun={ai=>action(async()=>update(await post('/claims/'+selected+'/supervise?ai='+ai)))}/>}
 {result&&<><div className="summary"><Metric label="Carrier subtotal" value={money(totals.carrier_cents)}/><Metric label="Contractor subtotal" value={money(totals.contractor_cents)}/><Metric label="Net difference" value={money(totals.delta_cents)} detail="Contractor minus carrier" accent/></div>
 {claim.status==="approved" && <Supplement key={claim.id+"-"+claim.supplement?.version} claim={claim} busy={busy} submit={(path,data)=>action(async()=>update(await post("/claims/"+selected+"/supplement"+path,data)))}/>}
 {result && <ScopeReview claim={claim} busy={busy} onRun={()=>action(async()=>update(await post("/claims/"+selected+"/scope")))}/>}
 {result && <Suggestions claim={claim} busy={busy} onSuggest={()=>action(async()=>update(await post("/claims/"+selected+"/suggest")))}/>}
 <div className="tabs">{['findings','verification','audit'].map(t=><button key={t} className={t===tab?'current':''} onClick={()=>setTab(t)}>{t==='findings'?'Findings ('+result.findings.length+')':t==='verification'?'Verification':'Audit trail'}</button>)}</div>
 {tab==='findings'&&<><div className="section-bar"><div><b>{flagged.length} flagged · {outstanding.length} open</b><small>Quantity {money(totals.quantity_cents)} · Pricing {money(totals.pricing_cents)} · Scope {money(totals.scope_cents)}</small></div><select value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">All findings</option><option value="flagged">Flagged</option><option value="open">Open review</option></select></div>
 <div className="table-wrap"><table><thead><tr><th>Line item / evidence</th><th>Carrier</th><th>Contractor</th><th>Difference</th><th>Review</th></tr></thead><tbody>{visible.map(f=><tr key={f.id}><td><b>{(f.left[0]||f.right[0]).description}</b><small>{f.key[0]} · {f.key[1]} · {f.method}</small><div className="tags">{f.kinds.map(k=><span key={k}>{k}</span>)}</div></td><td>{money(f.left_cents)}</td><td>{money(f.right_cents)}</td><td className={f.delta_cents?'delta':''}>{money(f.delta_cents)}</td><td><button className="link" onClick={()=>openFinding(f)}>{f.decision?.decision|| (requiresReview(f)?'Review':'Inspect')} →</button></td></tr>)}</tbody></table>{!visible.length&&<p className="empty small">No findings in this view.</p>}</div>
 <div className="review-footer"><div><b>{claim.status==='approved'?'Report approved':outstanding.length?'Review outstanding findings':'Ready for report approval'}</b><small>Approval confirms this report only, not coverage or payment.</small></div>{claim.status==='review'&&<button className="primary" disabled={outstanding.length>0||busy} onClick={()=>{setNote('');setDialog({type:'approve'})}}>Approve report</button>}</div></>}
 {tab==='verification'&&<div className="checks">{Object.entries(result.verification.checks).map(([k,v])=><div key={k}><span className={v?'pass':'fail'}>{v?'✓':'×'}</span>{k}</div>)}<p>Mechanical verification does not establish appropriate scope, pricing or coverage.</p></div>}
 </>}
 {!result&&<div className="tabs"><button className={tab==='audit'?'current':''} onClick={()=>setTab(tab==='audit'?'findings':'audit')}>Audit trail</button></div>}
 {tab==='audit'&&<AuditTrail key={claim.id+'-'+claim._v} claim={claim}/>}
 {!result&&tab!=='audit'&&<div className="empty small">Run the six-worker workflow to generate a reconciliation report.</div>}
 </>}</section></div></>}
 {view==='evaluations'&&<><div className="metrics three"><Metric label="Benchmark library" value="20" detail="Synthetic estimate pairs"/><Metric label="Passed" value={evals?evals.passed+' / '+evals.total:'—'} detail="Last run"/><Metric label="Pass rate" value={evals?Math.round(evals.passed/evals.total*100)+'%':'—'} detail="Synthetic cases only"/></div><section className="panel"><div className="panel-heading"><div><h2>Benchmark results</h2><small>Expected deltas, grouping, discrepancy flags, extraction count and verification.</small></div></div><div className="table-wrap"><table><thead><tr><th>Case</th><th>Scenario</th><th>Expected delta</th><th>Actual delta</th><th>Checks</th><th>Status</th></tr></thead><tbody>{(evals?.results||samples).map(c=><tr key={c.id}><td>{String(c.id).padStart(2,'0')}</td><td><b>{c.title}</b></td><td>{c.expected_delta!=null?money(c.expected_delta):'—'}</td><td>{c.actual_delta!=null?money(c.actual_delta):'—'}</td><td>{c.checks?Object.values(c.checks).filter(Boolean).length+'/'+Object.keys(c.checks).length:'—'}</td><td>{evals?<Badge value={c.passed?'complete':'failed'}/>:<span className="muted">Not run</span>}</td></tr>)}</tbody></table></div><p className="footnote">This benchmark checks designed synthetic examples, not performance on actual insurer or contractor documents.</p></section></>}
 {view==='architecture'&&<><div className="architecture"><h2>Estimate reconciliation department</h2><p>Real local task execution, shared SQLite claim state and explicit human review. Worker stages run sequentially with durable status and evidence.</p><div className="worker-grid">{['Extraction|Parse supported estimate rows; retain page, raw line and file hash','Matching|Group by section, unit, code and curated aliases','Scope analysis|Detect missing line items and quantify differences','Pricing analysis|Calculate net cost and attribution with Decimal','Verification|Check row conservation, evidence and reconciled amounts','Reporting|Produce structured report and export'].map((s,i)=><div className="panel worker" key={s}><span className="task-number">{i+1}</span><h3>{s.split('|')[0]}</h3><p>{s.split('|')[1]}</p><span className="badge complete"><i/>Implemented</span></div>)}</div><section className="panel padding"><h2>Extension boundaries</h2><p><b>Implemented:</b> six deterministic workers, API, SQLite, PDF parsing for the supplied format, evaluation runner, human decisions and audit history.</p><p><b>Not implemented:</b> model-powered semantic agents, autonomous swarms, OCR, arbitrary estimate formats, distributed execution, carrier integrations, identity/authentication, coverage decisions and payments.</p></section></div></>}
 </main>
 {dialog&&<div className="overlay" onClick={()=>!busy&&setDialog(null)}><div className="modal" role="dialog" aria-modal="true" onClick={e=>e.stopPropagation()}><button className="close" onClick={()=>!busy&&setDialog(null)}>×</button>
 {dialog.type==='mapping'&&<ColumnMap send={documentAction} {...{claim,api,post,busy}} side={dialog.side} apply={async(path,body)=>{await documentAction(path,body);setDialog(null)}}/>}
 {dialog.type==='sample'&&<><h2>Load a synthetic claim</h2><p>Select one of the 20 benchmark scenarios. Creates a new local claim with two PDF sources.</p><label>Scenario<select value={sampleId} onChange={e=>setSampleId(e.target.value)}>{samples.map(s=><option key={s.id} value={s.id}>{s.id}. {s.title}</option>)}</select></label><button className="primary full" onClick={loadSample} disabled={busy}>Create sample claim</button></>}
 {dialog.type==='upload'&&<form onSubmit={upload}><h2>New estimate comparison</h2><p>Choose a PDF, UTF-8 CSV or Excel (.xlsx) for each side. Formats may differ. Use synthetic data only, up to 10 MB per file.</p>
 <div className="import-guide">
   <b>Table requirements</b>
   <p>Include description, quantity, unit, unit price and amount. End with one subtotal. Use a single Excel sheet with values only. For image-only PDFs, choose Preview documents &amp; review scans after upload.</p>
   <p>Download example CSVs</p>
   <a href="/carrier-example.csv" download>Carrier</a> · <a href="/contractor-example.csv" download>Contractor</a>
   <p>Custom headers · <a href="/mapping-example.csv" download>Mapping example</a></p>
   <p>Try a scanned comparison</p>
   <a href="/scanned-carrier.pdf" download>Scanned carrier PDF</a> · <a href="/scanned-counterpart.csv" download>Contractor CSV</a>
 </div><label>Claim label<input name="title" required placeholder="e.g. Synthetic roof estimate"/></label><label>Carrier estimate<input name="carrier" type="file" accept=".pdf,.csv,.xlsx" required/></label><label>Contractor estimate<input name="contractor" type="file" accept=".pdf,.csv,.xlsx" required/></label><button className="primary full" disabled={busy}>Create claim</button></form>}
 {dialog.type==='finding'&&<form onSubmit={submitReview}><h2>Finding {dialog.finding.id}</h2><p>{dialog.finding.key.join(' · ')} · {dialog.finding.method}</p><div className="evidence">{['left','right'].map((side,i)=><div key={side}><h3>{i?'Contractor':'Carrier'}</h3>{dialog.finding[side].length?dialog.finding[side].map(r=><div className="source-line" key={r.id}><b>{r.description}</b><small>{r.quantity} {r.unit} × ${r.rate} = {money(r.amount_cents)}</small><small>{r.evidence.file} · {locationLabel(r.evidence)}</small><code>{r.evidence.raw}</code></div>):<p>No corresponding line.</p>}</div>)}</div><EvidenceReview claim={claim} f={dialog.finding} busy={busy} onCheck={ai=>action(async()=>update(await post('/claims/'+selected+'/findings/'+dialog.finding.id+'/evidence?ai='+ai)))}/><Explanation claim={claim} f={dialog.finding} busy={busy} onExplain={()=>action(async()=>update(await post('/claims/'+selected+'/findings/'+dialog.finding.id+'/explain')))}/>{error&&<div role="alert" className="error">{error}</div>}<label>Reviewer<input value={reviewer} onChange={e=>setReviewer(e.target.value)} required disabled={claim.status==='approved'}/></label><label>Decision<select value={choice} onChange={e=>setChoice(e.target.value)} disabled={claim.status==='approved'}><option value="accepted">Accept finding</option><option value="rejected">Reject finding (document reason)</option><option value="needs_review">Escalate for review</option></select></label><label>Review note<textarea value={note} required={choice!=='accepted'} onChange={e=>setNote(e.target.value)} disabled={claim.status==='approved'}/></label>{claim.status==='review'&&<button className="primary full" disabled={busy}>Save review</button>}</form>}
 {dialog.type==='approve'&&<form onSubmit={approve}><h2>Approve reconciliation report</h2><p>This records a review decision. Original amounts remain unchanged, including findings rejected with notes. It does not authorize payment.</p><label>Reviewer<input required value={reviewer} onChange={e=>setReviewer(e.target.value)}/></label><label>Approval note<textarea value={note} onChange={e=>setNote(e.target.value)}/></label><button className="primary full" disabled={busy}>Confirm approval</button></form>}
 {error&&<p className="error">{error}</p>}</div></div>}
 </div>}
function AuditTrail({claim}){
 const [check,setCheck]=useState(null),[attempt,setAttempt]=useState(0)
 useEffect(()=>{
   const controller=new AbortController()
   api('/claims/'+claim.id+'/audit/verify',{signal:controller.signal,cache:'no-store'})
     .then(data=>{if(!controller.signal.aborted)setCheck(data)})
     .catch(e=>{if(!controller.signal.aborted)setCheck({error:e.message})})
   return ()=>controller.abort()
 },[claim.id,attempt])
 const stale=check && !check.error && check.events!==claim.audit.length
 function verify(){setCheck(null);setAttempt(n=>n+1)}
 return <div className="checks">
   <section className={'audit-check '+(!check?'pending':check.error||!check.ok||stale?'warning':'valid')}>
     <div aria-live="polite">
       {!check?<b>Verifying audit chain…</b>:check.error?
         <b role="alert">Verification unavailable · {check.error}</b>:<>
         <b>{!check.ok?'Chain broken at event #'+check.broken_at:stale?'Event count changed':'Chain verified'}</b>
         <p>{check.events} {check.events===1?'event':'events'} · {check.keyed?'HMAC-SHA-256 · keyed':'SHA-256 · unkeyed'}</p>
         {!check.keyed && <p>Anyone with database write access can recompute an unkeyed chain.</p>}
         {stale && <p>Reselect this claim in the queue to load the current history.</p>}
         {!check.ok && <p>Review the event history and audit key configuration before relying on this record.</p>}
         <details><summary>{check.ok?'Chain head':'Last verified hash'}</summary><code>{check.head}</code></details>
       </>}
     </div>
     <button className="secondary" disabled={!check} onClick={verify}>{check?.error?'Retry verification':'Verify again'}</button>
   </section>
   {claim.audit.map(e=><div className={'audit'+(check?.broken_at===e.seq?' audit-broken':'')} key={e.seq}>
     <small>#{e.seq} · {new Date(e.at).toLocaleString()}</small><b>{e.action}</b><span>{e.detail}</span>
   </div>)}
 </div>
}

function Supervisor({claim,busy,onRun,onReview}){
 const flow=claim.supervisor
 const approved=claim.status==='approved'
 const referrals=claim.result?.findings.filter(f=>flow?.queue[f.id] && (flow.recheck?.includes(f.id)||!f.decision||f.decision.decision==='needs_review'))||[]
 const net=claim.result?.findings.reduce((n,f)=>n+(f.decision?.decision==='accepted'?f.delta_cents:0),0)
 if(approved && !flow) return null
 return <section className="ai-review">
   <b>Workflow supervisor</b>
   {flow?.screening && <>
     <p>{flow.screening.pairs??'Over 40'} candidate pairs · {flow.screening.sections} roofing sections · {referrals.length} open referrals</p>
     {Object.entries(flow.jobs).map(([name,j])=><div key={name}>{name} · {j.status} · attempts {j.attempts}</div>)}
     {referrals.map(f=><div key={f.id}><button className="link" disabled={busy} onClick={()=>onReview(f)}>Inspect {f.id}</button> · {flow.queue[f.id].join(' · ')}</div>)}
   </>}
   {approved ? <>
     <p>{claim.supplement?claim.supplement.status==='approved'?'Supplement approved':'Waiting for supplement approval':net>0?'Report approved. Continue to prepare the supplement.':'No positive accepted balance. No supplement needed.'}</p>
     {!claim.supplement && net>0 && <button disabled={busy} className="secondary" onClick={()=>onRun(false)}>Continue to local draft</button>}
   </>:<>
     <p>Compare estimates, screen for matching and scope candidates, and recheck source evidence. You review findings before drafting.</p>
     <button disabled={busy} className="secondary" onClick={()=>onRun(false)}>{flow?'Resume locally':'Run supervisor locally'}</button>
     <p>Optional AI analysis sends item descriptions, units, codes, IDs and comparison directions to OpenAI for matching, scope checks and explanations. Up to eight calls per click. Synthetic data only. Charges may apply.</p>
     <button disabled={busy} className="secondary" onClick={()=>onRun(true)}>{flow?'Continue with AI':'Run supervisor with AI'}</button>
     {flow?.unsafe && <p>AI paused pending independent verification. Inspect the original files.</p>}
     {flow?.remaining>0 && <span> {flow.remaining} optional AI tasks available, including retries</span>}
   </>}
 </section>
}

function Supplement({claim,busy,submit}){
 const draft=claim.supplement
 const [body,setBody]=useState(draft?.body||'')
 const [name,setName]=useState('')
 const net=claim.result.findings.reduce((n,f)=>n+(f.decision?.decision==='accepted'?f.delta_cents:0),0)
 if(!draft) return <section className="ai-review">
   <b>Supplement request · {money(net)} accepted net</b>
   {net<=0?<p>A request requires a positive balance after accepted credits.</p>:<>
     <p>Recheck the approved report against both source files and include accepted increases and credits. Nothing is sent to the carrier.</p>
     <button disabled={busy} className="secondary" onClick={()=>submit('')}>Draft locally</button>
     <p>AI drafting sends accepted item descriptions, units, difference types and adjustment directions to OpenAI. Synthetic data only. API charges may apply.</p>
     <button disabled={busy} className="secondary" onClick={()=>submit('?ai=true')}>Draft with AI</button>
   </>}
 </section>
 const editable=draft.status==='draft'
 const dirty=body.trim()!==draft.body
 return <section className="ai-review supplement">
   <b>Supplement · {draft.status} · version {draft.version} · {draft.source}</b>
   <pre>{draft.heading}</pre>
   {editable?<label>Request text<textarea rows="5" maxLength={5000} value={body} disabled={busy} onChange={e=>setBody(e.target.value)}/></label>:<p>{draft.body}</p>}
   <pre>{draft.schedule}</pre><p>{draft.closing}</p>
   {editable?<>
     <button className="secondary" disabled={busy||!dirty||!body.trim()} onClick={()=>submit('/edit',{body,version:draft.version})}>Save edits</button>
     <p>Check the wording and figures before approval. Approval locks this version for download. It does not send the request.</p>
     <label>Approver name<input value={name} maxLength={80} onChange={e=>setName(e.target.value)}/></label>
     <button className="primary" disabled={busy||dirty||!name.trim()} onClick={()=>submit('/approve',{reviewer:name,version:draft.version})}>Approve supplement</button>
   </>:<>
     <p>Approved by {draft.reviewer} · {new Date(draft.approved_at).toLocaleString()}</p>
     <a className="secondary" href={'/api/claims/'+claim.id+'/supplement'}>Download supplement (.txt)</a>
   </>}
 </section>
}
function EvidenceReview({claim,f,busy,onCheck}){
 const review=claim.evidence_reviews?.[f.id]
 const editable=claim.status==='review'
 if(!review && !editable) return null
 return <section className="ai-review">
   <b>Source evidence {review && ' · '+review.status}</b>
   {review && <>
     {review.notes.map(note=><p key={note}>{note}</p>)}
     {review.citations.map(r=><p key={r.ref}>
       <strong>{r.ref}</strong> · <a href={'/api/claims/'+claim.id+'/source/'+r.side}>{r.side} PDF</a> · page {r.page}, line {r.line} · {r.description} ({r.unit}){r.related?' · possible counterpart':''}
     </p>)}
     {review.ai && <article><b>AI follow-up · {review.ai.refs.join(', ')}</b><p>{review.ai.question}</p></article>}
   </>}
   {editable && <>
     <p>Recheck this finding against both saved files locally. Estimates alone cannot establish damage or completed work.</p>
     <button type="button" className="secondary" disabled={busy} onClick={()=>onCheck(false)}>Check evidence</button>
     {!!review?.citations.length && <>
       <p>Send descriptions, units, row references, sides and check results to OpenAI for a follow-up question. Synthetic data only. API charges may apply.</p>
       <button type="button" className="secondary" disabled={busy} onClick={()=>onCheck(true)}>Suggest verification question</button>
     </>}
   </>}
 </section>
}

function Explanation({claim,f,busy,onExplain}){
 const saved=claim.explanations?.[f.id]
 if(!f.kinds.length) return null
 return <section className="ai-review">
   <b>Contractor minus carrier · {money(f.delta_cents)}</b>
   {f.kinds.includes('quantity') && <p>Carrier quantity {f.quantity_left} {f.key[1]} → contractor quantity {f.quantity_right} {f.key[1]}. The quantity change accounts for {money(f.quantity_cents)} at the carrier rate.</p>}
   {f.kinds.includes('pricing') && <p>The difference in effective unit prices accounts for {money(f.price_cents)} at the contractor quantity, including rounding.</p>}
   {f.kinds.includes('scope') && <p>Only the {f.left.length?'carrier':'contractor'} estimate has a matching line. This accounts for {money(f.scope_cents)}.</p>}
   {saved && <>
     <p>AI explanation · {saved.model} · Verify against the rows above.</p>
     {saved.parts.map(p=><article key={p.driver}><b>{p.driver}{p.cents!=null?' · '+money(p.cents):''}</b><p>{p.explanation}</p></article>)}
   </>}
   {claim.status==='review' && <>
     <p>Send descriptions, unit, difference types and comparison directions to OpenAI. Synthetic data only. API charges may apply.</p>
     <button type="button" className="secondary" disabled={busy} onClick={onExplain}>{saved?'Refresh explanation':'Explain difference'}</button>
   </>}
 </section>
}

function ScopeReview({claim,busy,onRun}){
 const review=claim.scope_review
 const findings=claim.result.findings
 const eligible=findings.some(f=>f.key[0] && ['SHINGLE','TEAROFF'].includes(f.key[2]))
 if(!review && !(eligible && claim.status==='review')) return null
 return <section className="ai-review">
   <b>AI roofing scope review</b>
   {claim.status==='review' && <>
     <p>Check for related work that may be missing from either estimate. Sends descriptions, codes, units and anonymous section numbers with finding IDs to OpenAI. Synthetic data only. API charges may apply.</p>
     <button className="secondary" disabled={busy} onClick={onRun}>{review?'Refresh scope review':'Check roofing scope'}</button>
   </>}
   {review && <>
     <p>{review.model} · {new Date(review.at).toLocaleString()} · {review.sections} sections reviewed</p>
     <p>{review.checks.length?'Verify each suggestion against the source. Work may be bundled or listed under another name.':'No checks suggested. This does not establish that the scope is complete.'}</p>
     {review.checks.map(check=>{
       const refs=findings.filter(f=>check.evidence.includes(f.id))
       return <article key={check.activity+refs[0].id}>
         <b>{check.activity} · {refs[0].key[0]}</b>
         <div>Check the {check.sides.join(' and ')} estimate{check.sides.length>1?'s':''}</div>
         <p>{check.reason}</p>
         <details><summary>Source evidence · {check.evidence.join(', ')}</summary>
           {refs.map(f=>['left','right'].map((field,i)=>f[field].map(row=>{
             const side=i?'contractor':'carrier'
             return <p key={row.id}><a href={'/api/claims/'+claim.id+'/source/'+side}>{side} source</a> · {locationLabel(row.evidence)} · {row.description}</p>
           })))}
         </details>
       </article>
     })}
   </>}
 </section>
}
function Suggestions({claim,busy,onSuggest}){
 const ai=claim.semantic
 const findings=claim.result.findings
 const eligible=findings.some(a=>a.scope==='carrier only' && findings.some(b=>
   b.scope==='contractor only' && a.key[0]===b.key[0] && a.key[1]===b.key[1]))
 if(!ai && !(eligible && claim.status==='review')) return null
 return <section className="ai-review">
   <b>AI match suggestions</b>
   {claim.status==='review' && <>
     <p>Send unmatched item descriptions, units and finding IDs to OpenAI. Use synthetic data only. API charges may apply.</p>
     <button className="secondary" disabled={busy} onClick={onSuggest}>{ai?'Refresh suggestions':'Suggest matches'}</button>
   </>}
   {ai && <>
     <p>{ai.model} · {ai.matches.length} suggestions from {ai.candidates} pairs. Verify against the original files. Totals and decisions remain unchanged.</p>
     {ai.matches.map(({ids,reason})=><article key={ids[0]}>
       {ids.map((id,i)=>{
         const f=findings.find(x=>x.id===id)
         return <div key={id}><b>{i?'Contractor':'Carrier'} {id}</b> · {[...f.left,...f.right].map(r=>r.description).join(', ')}</div>
       })}
       <p>{reason}</p>
     </article>)}
   </>}
 </section>
}
function Metric({label,value,detail,accent}){return <div className={'metric '+(accent?'accent':'')}><span>{label}</span><strong>{value}</strong>{detail&&<small>{detail}</small>}</div>}
createRoot(document.getElementById('root')).render(<App/>);

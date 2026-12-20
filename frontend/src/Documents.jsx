import {FieldPicker,problems} from './ColumnMap.jsx'
import React,{useEffect,useState} from 'react'

function Page({url,page,count,onPage}){
 const [image,setImage]=useState(null)
 const [error,setError]=useState('')
 const [zoom,setZoom]=useState(false)
 useEffect(()=>{
   const controller=new AbortController()
   let blob
   setImage(null)
   setError('')
   fetch(url+'/pages/'+page,{signal:controller.signal}).then(async r=>{
     if(!r.ok)throw Error((await r.json()).detail||'Preview unavailable')
     const file=await r.blob()
     if(controller.signal.aborted)return
     blob=URL.createObjectURL(file)
     setImage({src:blob,pages:Number(r.headers.get('X-Page-Count'))})
   }).catch(e=>{if(!controller.signal.aborted)setError(e.message)})
   return ()=>{controller.abort();if(blob)URL.revokeObjectURL(blob)}
 },[url,page])
 const total=count||image?.pages
 return <div className="doc-page">
   <div className="doc-tools">
     <button disabled={page===1} onClick={()=>onPage(page-1)}>Previous</button>
     <span>Page {page} / {total||'…'}</span>
     <button disabled={!total||page>=total} onClick={()=>onPage(page+1)}>Next</button>
     <button onClick={()=>setZoom(!zoom)}>{zoom?'Fit':'Zoom'}</button>
   </div>
   <div className="page-scroll">{error?<p role="alert">{error}</p>:image?
     <img className={zoom?'zoom':''} src={image.src} alt={'Original estimate page '+page}/>:
     <p>Rendering page…</p>}</div>
 </div>
}

function Source({side,claim,busy,send,onEditing,post}){
 const [page,setPage]=useState(1)
 const doc=claim.documents?.[side]
 const [pages,setPages]=useState(()=>doc?.confirmed||doc?.pages.map(p=>p.text))
 const [reviewer,setReviewer]=useState('')
 const [editing,setEditing]=useState(false)
 function edit(active){
   setEditing(active)
   onEditing(side,active)
 }
 const [error,setError]=useState('')
 const url='/api/claims/'+claim.id+'/documents/'+side
 const editable=['ready','failed'].includes(claim.status)
 const [mapping,setMapping]=useState(null)
 const [columns,setColumns]=useState(doc?.columns||null)
 async function mapScan(){
   setError('')
   try{
     const data=await post(url.slice(4)+'/columns',pages)
     setColumns(columns||data.suggested)
     setMapping(data)
   }catch(e){setError(e.message)}
 }
 const current=doc?.pages[page-1]
 const checking=doc && editable && (!doc.confirmed||editing)
 async function request(path,body){
   setError('')
   try{await send(url.slice(4)+path,body);edit(false)}
   catch(e){setError(e.message)}
 }
 return <section className="doc-source">
   <h3>{side==='carrier'?'Carrier':'Contractor'}</h3>
   <Page url={url} page={page} count={doc?.pages.length} onPage={setPage}/>
   {!doc && editable && <><p>For image-only PDFs up to five pages, use English OCR on this server.</p>
     <button className="secondary" disabled={busy} onClick={()=>request('/ocr')}>Read {side} scan</button></>}
   {current && <>
     <p><b>OCR confidence · {current.confidence}/100</b> · Average word score before edits</p>
     {current.lines.filter(l=>l.confidence<80).map((l,i)=><p className="uncertain" key={i}>Check · {l.confidence}/100 · {l.text}</p>)}
     {checking?<div>
       <p>Check every page against the original. Separate columns with | and finish with one total on the last page.</p>
       <details><summary>Example layout</summary><pre>{'Description | Qty | Unit | Rate | Amount\nRoof vent | 2 | EA | 35.00 | 70.00\nTotal | 70.00'}</pre></details>
       <label>Transcription · page {page}<textarea rows={9} value={pages[page-1]} disabled={busy}
         onChange={e=>{setColumns(null);setMapping(null);setPages(pages.map((v,i)=>i===page-1?e.target.value:v))}}/></label>
       <button className="link" disabled={busy} onClick={mapScan}>Map scan columns</button>
       {mapping&&<FieldPicker data={mapping} columns={columns} change={setColumns} disabled={busy}/>}
       {columns&&<p>Editing the transcription resets the mapping. Check it again before confirming.</p>}
       <label>Reviewer name<input value={reviewer} maxLength={80} onChange={e=>setReviewer(e.target.value)}/></label>
       <button className="primary" disabled={busy||!reviewer.trim()||!!(columns&&problems(columns).length)} onClick={()=>request('/confirm',{pages,columns,reviewer,version:claim._v})}>Confirm all {doc.pages.length} {doc.pages.length===1?'page':'pages'}</button>
       {editing&&<button disabled={busy} className="link" onClick={()=>{setPages(doc.confirmed);setMapping(null);setColumns(doc.columns||null);edit(false)}}>Discard edits</button>}
       <p>Changes are saved on confirmation. Stay on this claim until then.</p>
     </div>:<>
       <p>Confirmed by {doc.reviewer}</p>
       <pre>{doc.confirmed?.[page-1]}</pre>
       {editable&&<button className="link" disabled={busy} onClick={()=>edit(true)}>Edit transcription</button>}
     </>}
     <details><summary>Original OCR text</summary><pre>{current.text}</pre></details>
   </>}
   {error&&<p role="alert" className="uncertain">{error}</p>}
 </section>
}

export default function Documents({claim,busy,send,onEditing,post}){
 const [open,setOpen]=useState(!!claim.documents)
 const [visited,setVisited]=useState(!!claim.documents)
 const sides=['carrier','contractor'].filter((_,i)=>/\.pdf$/i.test(claim.files[i]))
 if(!sides.length)return null
 return <div className="documents">
   <button className="link" aria-expanded={open} onClick={()=>{setVisited(true);setOpen(!open)}}>{open?'Hide documents':'Preview documents & review scans'}</button>
   {Object.values(claim.documents||{}).some(d=>!d.confirmed)&&<p role="status">Confirm the transcription before running a comparison.</p>}
   <div hidden={!open}>{visited&&<div className="doc-grid">{sides.map(side=>
     <Source key={side+!!claim.documents?.[side]} {...{claim,side,busy,send,onEditing,post}}/>
   )}</div>}</div>
 </div>
}

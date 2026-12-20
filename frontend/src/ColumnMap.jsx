import React,{useEffect,useState} from 'react'

const fields={
 description:'Description',quantity:'Quantity',unit:'Unit',rate:'Unit price',amount:'Amount',
 section:'Section',code:'Item code',id:'Line ID',ignore:'Ignore text'
}
const required=['description','quantity','unit','rate','amount']

export function problems(columns){
 const missing=required.filter(k=>!columns.includes(k))
 const duplicates=columns.filter((v,i)=>v&&v!=='ignore'&&columns.indexOf(v)!==i)
 return [
   columns.includes('') && 'Assign each column or choose Ignore text.',
   missing.length>0 && 'Missing '+missing.map(k=>fields[k]).join(', ')+'.',
   duplicates.length>0 && 'Assigned twice · '+[...new Set(duplicates)].map(k=>fields[k]).join(', ')
 ].filter(Boolean)
}

export function FieldPicker({data,columns,change,disabled}){
 const issues=problems(columns)
 return <div className="field-picker">
   <div className="map-tools">
     <b>{data.headers.length} columns · header {data.format==='pdf'||data.format==='ocr'?'on page '+data.page+', line ':'on row '}{data.line}</b>
     <button className="link" type="button" disabled={disabled} onClick={()=>change(data.suggested)}>Reset suggestions</button>
   </div>
   {data.headers.map((label,i)=>{
     const duplicate=columns[i] && columns[i]!=='ignore' && columns.filter(v=>v===columns[i]).length>1
     return <div className="map-row" key={i}>
       <div><b>{i+1}. {label||'Unnamed'}</b><small>{data.examples.map(r=>r[i]||'—').join(' · ')}</small></div>
       <select disabled={disabled} aria-label={'Column '+(i+1)+' '+label} aria-invalid={!columns[i]||!!duplicate}
         value={columns[i]} onChange={e=>change(columns.map((v,j)=>i===j?e.target.value:v))}>
         <option value="">Choose field…</option>
         {Object.entries(fields).map(([key,title])=><option key={key} value={key}>{title}{required.includes(key)?' *':''}</option>)}
       </select>
     </div>
   })}
   <div aria-live="polite">{issues.map(issue=><p className="map-warning" key={issue}>{issue}</p>)}</div>
 </div>
}

export default function ColumnMap({claim,side,api,post,apply,busy,send}){
 const path='/claims/'+claim.id+'/mapping/'+side
 const [data,setData]=useState(null),[columns,setColumns]=useState([])
 const [error,setError]=useState(''),[result,setResult]=useState(null),[checking,setChecking]=useState(false)
 useEffect(()=>{
   const controller=new AbortController()
   api(path,{signal:controller.signal}).then(d=>{
     if(controller.signal.aborted)return
     setColumns(d.saved||d.suggested)
     setData(d)
   }).catch(e=>{if(!controller.signal.aborted)setError(e.message)})
   return ()=>controller.abort()
 },[path])
 function change(next){setColumns(next);setResult(null);setError('')}
 const [consent,setConsent]=useState(false)
 const advice=claim.column_advice?.[side]
 async function propose(){
   setConsent(false)
   setError('')
   try{
     const state=await send(path+'/ai',{allow_openai:true,version:data.version})
     setData({...data,version:state._v})
   }catch(e){setError(e.message)}
 }
 async function check(save){
   setError('')
   setChecking(true)
   try{
     const body={version:data.version,columns}
     if(save)await apply(path,body)
     else setResult(await post(path+'/validate',body))
   }catch(e){setError(e.message)}
   finally{setChecking(false)}
 }
 const locked=busy||checking
 return <>
   <div className="eyebrow">{side.toUpperCase()} ESTIMATE</div>
   <h2>Map columns</h2>
   <p>{claim.files[side==='carrier'?0:1]}</p>
   {!data&&!error&&<p>Reading source columns…</p>}
   {data&&<>
     <p>Match each heading to a field. Examples come from the first few items. Fields marked * are required. Only ignore nonfinancial text.</p>
     <div className="document-ai">
       <b>AI column suggestions</b>
       <p>Send headings and sample value types to OpenAI. Keep personal information out of headers. Synthetic data only. API charges may apply.</p>
       <label><input type="checkbox" disabled={locked} checked={consent} onChange={e=>setConsent(e.target.checked)}/> Allow OpenAI for these columns</label>
       <button className="secondary" disabled={locked||!consent} onClick={propose}>Suggest fields with AI</button>
       {advice&&<>
         <p>{advice.columns.map((key,i)=>(i+1)+'. '+(fields[key]||'Unknown')).join(' · ')}</p>
         {advice.uncertain.length>0&&<p>Double-check columns {advice.uncertain.join(', ')}</p>}
         <button className="link" disabled={locked} onClick={()=>change(advice.columns)}>Use suggestions in editor</button>
       </>}
     </div>
     <FieldPicker {...{data,columns,change}} disabled={locked}/>
   </>}
   {error&&<div className="error" role="alert">{error}</div>}
   {result&&<div className="map-verified" role="status">
     <b>{result.count} items · ${(result.total_cents/100).toFixed(2)} subtotal</b>
     <div>All rows reconcile. {result.checked?'Second reader confirmed the values.':'Verify the PDF manually.'}</div>
     {result.sample.map(r=><div key={r.id}>{r.description} · {r.quantity} {r.unit} × ${r.rate} = ${(r.amount_cents/100).toFixed(2)}</div>)}
   </div>}
   {data&&<button className="primary full" disabled={locked||problems(columns).length>0}
     onClick={()=>check(!!result)}>{locked?'Checking…':result?'Save mapping':'Validate all rows'}</button>}
 </>
}

import {JSDOM} from 'jsdom';
import {readFileSync,readdirSync} from 'node:fs';
import {strict as assert} from 'node:assert';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
const base=process.env.TEST_URL||'http://127.0.0.1:8766';
const dom=new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>',{url:base,pretendToBeVisual:true});
globalThis.window=dom.window;globalThis.document=dom.window.document;
globalThis.MutationObserver=dom.window.MutationObserver;
const nativeFetch=globalThis.fetch;globalThis.fetch=(url,options)=>nativeFetch(new URL(url,base),options);
let scanClaim,visionClaim
if(process.env.TEST_OCR){
 const form = new FormData()
 form.set('title','OCR check')
 for(const [side,name] of [['carrier','scanned-carrier.pdf'],['contractor','scanned-counterpart.csv']]){
   form.set(side,await (await fetch('/'+name)).blob(),name)
 }
 if(process.env.MOCK_DOCUMENT_API==='1')
   visionClaim=await (await fetch('/api/claims',{method:'POST',body:form})).json()
 scanClaim=await (await fetch('/api/claims',{method:'POST',body:form})).json()
}
const mapForm=new FormData()
mapForm.set('title','Custom columns')
for(const [side,file] of [['carrier','carrier-example.csv'],['contractor','mapping-example.csv']]){
 mapForm.set(side,await (await fetch('/'+file)).blob(),file)
}
const custom=await (await fetch('/api/claims',{method:'POST',body:mapForm})).json()
const first=await (await fetch('/api/samples/1',{method:'POST'})).json()
const second=await (await fetch('/api/samples/4',{method:'POST'})).json()
const requests=[]
let auditOverride=null,failDetail=false
globalThis.fetch=(url,options)=>{
 requests.push(String(url))
 if(failDetail && url==='/api/claims/'+first.id)return Promise.resolve(new Response('',{status:503}))
 if(auditOverride && String(url).endsWith('/audit/verify')) return Promise.resolve(auditOverride())
 return nativeFetch(new URL(url,base),options)
}
const bundle=readdirSync('dist/assets').find(x=>x.endsWith('.js'));
await import(pathToFileURL(resolve('dist/assets',bundle)).href);
async function wait(fn,what){for(let i=0;i<150;i++){const v=fn();if(v)return v;await new Promise(r=>setTimeout(r,40))}throw Error('Timeout: '+what+'\n'+document.body.textContent.slice(0,3000))}
const button=text=>[...document.querySelectorAll('button')].find(x=>x.textContent.trim().includes(text)&&!x.disabled);
const click=async text=>(await wait(()=>button(text),text)).click();
await wait(()=>document.querySelector('.claim-header')?.textContent.includes(second.id),'latest claim')
assert(requests.includes('/api/claims?summary=true'))
assert(!requests.includes('/api/claims'))
assert(!requests.includes('/api/claims/'+first.id))
failDetail=true
await click(first.id)
await wait(()=>button('Retry'),'detail failure')
assert(!document.querySelector('.claim-header'))
failDetail=false
await click('Retry')
await wait(()=>document.querySelector('.claim-header')?.textContent.includes(first.id),'selected claim')
assert(requests.includes('/api/claims/'+first.id))
await click('Audit trail')
await wait(()=>document.body.textContent.includes('Chain verified'),'initial audit')
assert(requests.includes('/api/claims/'+first.id+'/audit/verify'))
auditOverride=()=>Response.json({ok:false,broken_at:first.audit[0].seq,events:1,head:'0'.repeat(64),keyed:true})
await click('Verify again')
await wait(()=>document.querySelector('.audit-broken'),'broken event')
assert(document.body.textContent.includes('HMAC-SHA-256'))
auditOverride=()=>new Response('',{status:503})
await click('Verify again')
await wait(()=>button('Retry verification'),'verification error')
assert(!document.querySelector('.audit-broken'))
auditOverride=null
await click('Retry verification')
await wait(()=>document.body.textContent.includes('Chain verified'),'audit recovery')
await click(custom.id)
await click('Map contractor columns')
await wait(()=>document.querySelectorAll('.map-row select').length===7,'mapping preview')
function mapColumn(i,value){
 const select=document.querySelectorAll('.map-row select')[i]
 select.value=value
 select.dispatchEvent(new window.Event('change',{bubbles:true}))
}
assert(!button('Validate all rows'))
assert(!button('Suggest fields with AI'))
if(visionClaim){
 document.querySelector('.modal .document-ai input').click()
 await click('Suggest fields with AI')
 await wait(()=>button('Use suggestions in editor'),'model advice')
 assert(!button('Validate all rows'))
 await click('Use suggestions in editor')
 await wait(()=>button('Validate all rows'),'apply suggested columns')
}
mapColumn(3,'quantity')
mapColumn(4,'rate')
mapColumn(5,'amount')
mapColumn(6,'ignore')
await click('Validate all rows')
await wait(()=>button('Save mapping'),'verified mapping')
assert(document.querySelector('.map-verified').textContent.includes('$1391.50'))
mapColumn(3,'rate')
assert(!button('Save mapping'))
mapColumn(3,'quantity')
await click('Validate all rows')
await click('Save mapping')
await wait(()=>button('Edit contractor columns'),'persisted mapping')
await click('Run comparison')
await wait(()=>document.querySelector('.summary')?.textContent.includes('$328.50'),'mapped comparison')
if(visionClaim){
 await click(visionClaim.id)
 await click('Preview documents')
 await wait(()=>document.querySelector('.doc-source .document-ai input'),'permission checkbox')
 assert(!button('Read with AI fallback'))
 document.querySelector('.doc-source .document-ai input').click()
 await click('Read with AI fallback')
 await wait(()=>document.querySelector('.doc-source textarea'),'vision draft')
 assert(document.body.textContent.includes('Vision draft'))
 assert(document.body.textContent.includes('230 input'))
 assert(!button('Run comparison'))
 typeIn('.doc-source input','Test reader')
 await click('Confirm all')
 await click('Run comparison')
 await wait(()=>document.querySelector('.summary')?.textContent.includes('$35.00'),'vision comparison')
}
if(scanClaim){
 await click(scanClaim.id)
 await click('Preview documents')
 await wait(()=>document.querySelector('.page-scroll img'),'rendered scan')
 await click('Read carrier scan')
 await wait(()=>document.querySelector('.doc-source textarea'),'OCR transcript')
 assert(!button('Run comparison'))
 assert(document.querySelector('.doc-source textarea').value.includes('70.00'))
 await click('Map scan columns')
 await wait(()=>document.querySelector('.doc-source .map-row'),'scan mapping')
 typeIn('.doc-source input','Sample reader')
 await click('Confirm all')
 await click('Edit transcription')
 await wait(()=>!button('Run comparison'),'prevent running during edits')
 typeIn('.doc-source textarea','unsaved correction')
 await click('Hide documents')
 await click('Preview documents')
 assert.equal(document.querySelector('.doc-source textarea').value,'unsaved correction')
 await click('Discard edits')
 await click('Run comparison')
 await wait(()=>document.body.textContent.includes('independently checked'),'sheet verification')
 assert(document.querySelector('.summary').textContent.includes('$35.00'))
}
await click('Load sample');
await click('Create sample claim');
await click('Run supervisor locally');
await wait(()=>document.body.textContent.includes('$165.00'),'net delta');
await wait(()=>button('Check roofing scope'),'scope review available');
for(let i=0;i<3;i++){await click('Review →');await wait(()=>button('Explain difference'),'explanation available');await click('Check evidence');await wait(()=>button('Suggest verification question'),'source citations');await click('Save review');await wait(()=>!document.querySelector('.overlay'),'review saved')}
await click('Approve report');
await click('Confirm approval');
await wait(()=>document.querySelector('.claim-header .badge.approved'),'report approval');
await click('Continue to local draft');
await wait(()=>document.body.textContent.includes('Net adjustment requested · $165.00'),'supplement total');
function typeIn(selector,value){
 const field=document.querySelector(selector)
 Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field),'value').set.call(field,value)
 field.dispatchEvent(new window.Event('input',{bubbles:true}))
}
typeIn('.supplement textarea','Please review the attached comparison.')
await click('Save edits')
await wait(()=>document.body.textContent.includes('version 2'),'saved supplement')
typeIn('.supplement input','Sample reviewer')
await click('Approve supplement')
const link=await wait(()=>document.querySelector('.supplement a'),'approved download')
const letter=await (await fetch(link.getAttribute('href'))).text()
assert(letter.includes('Please review the attached comparison.'))
assert(letter.includes('$165.00'))
await click('Audit trail')
await wait(()=>document.body.textContent.includes('Chain verified'),'approved audit')
assert(document.querySelectorAll('.checks .audit').length>3)
await click('New claim')
await wait(()=>document.querySelector('input[name="carrier"]'),'import dialog')
const example=new FormData()
example.set('title','CSV import check')
for(const side of ['carrier','contractor']){
 const file=side+'-example.csv'
 assert(document.querySelector('input[name="'+side+'"]').accept.includes('.xlsx'))
 const response=await fetch('/'+file)
 assert(response.ok)
 example.set(side,await response.blob(),file)
}
const uploaded=await (await fetch('/api/claims',{method:'POST',body:example})).json()
const comparison=await (await fetch('/api/claims/'+uploaded.id+'/run',{method:'POST'})).json()
assert.equal(comparison.result.totals.delta_cents,32850)
document.querySelector('.modal .close').click()
await click('Evaluations');
await click('Run 20 cases');
await wait(()=>document.body.textContent.includes('20 / 20'),'benchmark');
assert(document.body.textContent.includes('100%'));
console.log('DOM + live API smoke test passed: summaries, detail retry, audit checks, sample, comparison, 3 reviews, approval, supplement edit and download, 20 eval cases.');
dom.window.close();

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
const bundle=readdirSync('dist/assets').find(x=>x.endsWith('.js'));
await import(pathToFileURL(resolve('dist/assets',bundle)).href);
async function wait(fn,what){for(let i=0;i<150;i++){const v=fn();if(v)return v;await new Promise(r=>setTimeout(r,40))}throw Error('Timeout: '+what+'\n'+document.body.textContent.slice(0,3000))}
const button=text=>[...document.querySelectorAll('button')].find(x=>x.textContent.trim().includes(text)&&!x.disabled);
const click=async text=>(await wait(()=>button(text),text)).click();
await click('Load sample');
await click('Create sample claim');
await click('Run comparison');
await wait(()=>document.body.textContent.includes('$165.00'),'net delta');
for(let i=0;i<3;i++){await click('Review →');await click('Save review');await wait(()=>!document.querySelector('.overlay'),'review saved')}
await click('Approve report');
await click('Confirm approval');
await wait(()=>document.querySelector('.claim-header .badge.approved'),'report approval');
await click('Evaluations');
await click('Run 20 cases');
await wait(()=>document.body.textContent.includes('20 / 20'),'benchmark');
assert(document.body.textContent.includes('100%'));
console.log('DOM + live API smoke test passed: sample, comparison, 3 reviews, approval, 20 eval cases.');
dom.window.close();

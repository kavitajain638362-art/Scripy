import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const html = readFileSync(new URL('../web/index.html', import.meta.url), 'utf8');
const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]);
function element() {
  return {hidden:false, value:'', open:false, textContent:'', dataset:{}, listeners:{},
    addEventListener(name,callback){this.listeners[name]=callback;},
    setAttribute(){}, focus(){}, replaceChildren(){}, reset(){},
    showModal(){this.open=true;}, close(){this.open=false;},
    getBoundingClientRect(){return {width:800,height:600};},
    getContext(){return null;}, closest(){return null;},querySelector(){return null;}};
}
const elements = new Map(ids.map(id => [id,element()]));
const document = {getElementById:id=>elements.get(id),documentElement:{dataset:{}},
  querySelector:()=>element(),querySelectorAll:()=>[],addEventListener(){}};
const windowEvents = {};
const context = vm.createContext({
  document, location:{origin:'http://127.0.0.1:8000',protocol:'http:',hash:'#home',href:'http://127.0.0.1:8000/'},
  localStorage:{getItem(){throw new Error('Storage blocked');},setItem(){throw new Error('Storage full');}},
  window:{addEventListener(name,handler){windowEvents[name]=handler;},dispatchEvent(event){windowEvents[event.type]?.();}},
  fetch:async()=>{throw new TypeError('Offline');}, URL,Headers,AbortController,Event,
  devicePixelRatio:1,setTimeout,clearTimeout,console,
});
let app = readFileSync(new URL('../web/app.js',import.meta.url),'utf8');
app = app.replace(/^import[^\n]+\n/gm, '');
app = "const configuredApi='';\n"+readFileSync(new URL('../web/accounts.js',import.meta.url),'utf8').replace('export function setupAccounts','function setupAccounts')+'\n'+app;
vm.runInContext(app,context,{timeout:2000});
assert.equal(document.documentElement.dataset.scripyReady,'true','Storage restrictions and missing canvas must not prevent startup');
assert.equal(typeof elements.get('enter').listeners.click,'function');
assert.equal(typeof elements.get('submit').listeners.click,'undefined');
assert.equal(typeof elements.get('source-form').listeners.submit,'function');
elements.get('enter').listeners.click();
assert.equal(elements.get('workspace').hidden,false);
assert.equal(elements.get('auth-dialog').open,true,'Offline startup must keep connection controls available');
vm.runInContext("rememberService('http://127.0.0.1:8000')",context);
elements.get('loading').value='browser';
vm.runInContext('capabilities({browser_enabled:false,accounts_enabled:true})',context);
assert.equal(elements.get('loading-hint').hidden,false,'HTTP-only services must explain unavailable browser rendering');
assert.equal(elements.get('loading').value,'standard','A previously selected browser mode must fall back to standard loading');

document.documentElement.dataset.scripyReady='false';
context.location.protocol='file:';
vm.runInContext(readFileSync(new URL('../web/boot.js',import.meta.url),'utf8'),context,{timeout:2000});
assert.match(elements.get('startup-title').textContent,/launcher/);
assert.equal(elements.get('startup-action').href,'http://127.0.0.1:8000/');
windowEvents['scripy:ready']();
assert.equal(elements.get('startup-notice').hidden,true);
console.log('Frontend startup regressions passed: blocked storage, missing canvas, offline controls and direct-file guidance.');

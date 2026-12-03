import {apiBase as configuredApi} from './config.js';
import {setupAccounts} from './accounts.js';

const $ = id => document.getElementById(id);
const terminal = new Set(['succeeded','partial','failed','cancelled']);
function savedService() {try {return localStorage.getItem('scripy.api')||'';}catch{return '';}}
function rememberService(value) {try {localStorage.setItem('scripy.api',value);}catch{/* Storage is optional; the connected tab keeps working. */}}
const state = {base: configuredApi || savedService() || location.origin, key:'', connected:false, profile:null, browserEnabled:true, accountsEnabled:true, registrationOpen:true, accountRetention:0,maxSaved:100,
  session:0, jobs:[], selected:null, records:[], cursor:0, events:[], eventCursor:0, generation:0, pollTimer:null, failures:0, batch:null, detail:null};
const controllers = new Set();
let noticeTimer, filterTimer;

function message(text) { $('notice').querySelector('span').textContent=text; $('notice').hidden=false; }
function toast(text) { $('toast').textContent=text; $('toast').hidden=false; clearTimeout(noticeTimer); noticeTimer=setTimeout(()=>$('toast').hidden=true,3500); }
function activity(action,resource='') {
  if(state.connected)api('/activity',{method:'POST',body:JSON.stringify({action,resource})}).catch(()=>{});
}
function baseUrl(value) {
  const url=new URL(value);
  if(!['http:','https:'].includes(url.protocol) || url.username || url.password || url.pathname!=='/' || url.search || url.hash) throw new Error('Use a service origin such as https://api.example.com, without a path or credentials.');
  if(location.protocol==='https:' && url.protocol!=='https:') throw new Error('An HTTPS website needs an HTTPS collection service.');
  return url.origin;
}
async function api(path, options={}) {
  const controller=new AbortController(); controllers.add(controller);
  const timer=setTimeout(()=>controller.abort(),15000);
  try {
    const headers=new Headers(options.headers);
    if(state.key&&!options.withoutAuthorization) headers.set('Authorization',`Bearer ${state.key}`);
    if(options.body) headers.set('Content-Type','application/json');
    const {withoutAuthorization,...fetchOptions}=options;
    const response=await fetch(`${state.base}/api/v1${path}`,{...fetchOptions,headers,signal:controller.signal,redirect:'error',cache:'no-store',credentials:'include'});
    if(!response.ok) {
      const payload=await response.json().catch(()=>({}));
      const error=new Error(payload.error?.message || `The service returned HTTP ${response.status}.`);error.status=response.status;if(response.status===401&&state.profile&&!path.startsWith('/auth/')){disconnectState();accountUI.prompt('login','Your session expired. Log in to see your saved collections.');}throw error;
    }
    return response.status===204 ? null : await response.json();
  } catch(error) {
    if(error.name==='AbortError') throw new Error('The service took too long to respond. Saved collections are retained; you can retry.');
    if(error instanceof TypeError) throw new Error('Could not reach the collection service. Check its address and connection settings.');
    throw error;
  } finally {clearTimeout(timer);controllers.delete(controller);}
}
function home() { $('workspace').hidden=true; $('landing').hidden=false; location.hash='home'; drawLandscape(); }
function workspace() {reportVisit('workspace'); $('landing').hidden=true; $('workspace').hidden=false; location.hash='workspace';$('workspace').focus(); if(!state.connected)state.accountsEnabled?accountUI.prompt():connectPrompt(); }
function connectPrompt() { $('api-url').value=state.base; $('api-key').value=''; $('connect-error').textContent=''; if(!$('connect-dialog').open) $('connect-dialog').showModal(); }
async function connect(base,key) {
  if(state.profile){await api('/auth/logout',{method:'POST'});disconnectState();}
  const nextBase=baseUrl(base);const old={base:state.base,key:state.key};for(const controller of controllers)controller.abort();state.session++;state.base=nextBase;state.key=key;
  try { capabilities(await api('/health'));await api('/jobs'); resetCollection();state.profile=null;state.connected=true;accountUI.render();rememberService(state.base);$('connection-state').textContent=key?'Workspace connected':'Local workspace';$('connection').textContent='Connection settings'; await refreshJobs();activity('workspace.connected'); }
  catch(error) { state.base=old.base;state.key=old.key;throw error; }
}
function resetCollection() {
  clearTimeout(state.pollTimer);state.generation++;state.selected=null;state.records=[];state.events=[];state.cursor=0;state.eventCursor=0;state.batch=null;state.detail=null;$('record-details').replaceChildren();if($('details-dialog').open)$('details-dialog').close();
  for(const id of ['record-count','page-count','product-count'])$(id).textContent='0';
  for(const id of ['cancel','export-json','export-csv','report','reuse','delete-job'])$(id).disabled=true;
  $('resume').hidden=true;$('job-warning').hidden=true;$('load-more').hidden=true;$('job-url').textContent='';$('job-status').textContent='Ready';$('job-status').className='status';$('results-title').textContent='The next discovery is yours.';$('poll-state').textContent='Waiting for a collection';
  $('filter').value='';$('kind').replaceChildren(new Option('All record types',''));renderRecords();renderEvents();
}
function urlName(value) {try {const u=new URL(value);return u.hostname+u.pathname;}catch{return value;}}
async function refreshJobs() {
  if(!state.connected) return;
  const session=state.session;const jobs=(await api('/jobs')).jobs;if(session!==state.session)return;state.jobs=jobs;
  $('job-count').textContent=state.jobs.length;
  const list=$('history-list');list.replaceChildren();
  if(!state.jobs.length){const p=document.createElement('p');p.textContent='Your saved collections will appear here.';list.append(p);}
  for(const job of state.jobs) {
    const button=document.createElement('button');button.className='history-row'+(state.selected?.id===job.id?' selected':'');
    const title=document.createElement('span');title.textContent=urlName(job.config.url);
    const status=document.createElement('span');status.className=`status ${job.status}`;status.textContent=job.status;
    const count=document.createElement('small');count.textContent=`${job.row_count.toLocaleString()} records`;
    button.append(title,status,count);button.addEventListener('click',()=>selectJob(job.id).catch(error=>message(error.message)));list.append(button);
  }
}
function jobMetrics(job) {
  $('results-title').textContent=job.status==='succeeded'?'Your collection is ready.':job.status==='partial'?'Collected with a few gaps.':job.status==='failed'?'This source needs attention.':job.status==='cancelled'?'Stopped. Your records are safe.':'Finding your next discovery…';
  $('job-status').textContent=job.status;$('job-status').className=`status ${job.status}`;
  $('record-count').textContent=job.row_count.toLocaleString();$('page-count').textContent=job.pages.toLocaleString();$('product-count').textContent=(job.types?.Product||0).toLocaleString();
  $('job-url').textContent=job.config.url;
  const warnings=[...(job.errors||[])];if(job.limited) warnings.push('The selected collection limit was reached. This is the data saved within that scope.');
  $('job-warning').hidden=!warnings.length;$('job-warning').textContent=warnings.join(' ');
  $('cancel').disabled=terminal.has(job.status)||job.status==='cancelling';
  $('resume').hidden=!['cancelled','failed','partial'].includes(job.status);
  for(const id of ['export-json','export-csv']) $(id).disabled=job.row_count===0;
  $('report').disabled=false;$('reuse').disabled=false;$('delete-job').disabled=!terminal.has(job.status);
  const selectedKind=$('kind').value;const kinds=['',...Object.keys(job.types||{})];
  if(kinds.join('|')!==[...$('kind').options].map(option=>option.value).join('|')) {
    $('kind').replaceChildren(...kinds.map(value=>{const option=document.createElement('option');option.value=value;option.textContent=value||'All record types';return option;}));
    if(kinds.includes(selectedKind)) $('kind').value=selectedKind;
  }
}
function rowQuery(after=0) {return new URLSearchParams({after,limit:200,q:$('filter').value,kind:$('kind').value}).toString();}
async function selectJob(identifier) {
  activity('collection.opened',identifier);
  clearTimeout(state.pollTimer); const generation=++state.generation;
  state.records=[];state.cursor=0;state.events=[];state.eventCursor=0;state.failures=0;
  $('filter').value='';$('kind').value='';$('history').hidden=true;
  state.selected={id:identifier};renderRecords();renderEvents();
  await poll(generation);
}
async function poll(generation) {
  if(generation!==state.generation||!state.selected||!state.connected) return;
  const identifier=state.selected.id;
  try {
    const [job, events]=await Promise.all([api(`/jobs/${identifier}`),api(`/jobs/${identifier}/events?after=${state.eventCursor}`)]);
    if(generation!==state.generation) return;
    state.selected=job;state.failures=0;jobMetrics(job);
    state.events.push(...events.events);state.events=state.events.slice(-150);
    if(events.events.length) state.eventCursor=events.events.at(-1).seq;renderEvents();
    if(state.records.length<500) await loadRecords(false,generation);
    if(generation!==state.generation)return;
    $('poll-state').textContent=terminal.has(job.status)?'Collection saved':'Live · updates every 2 seconds';
    if(terminal.has(job.status)) {await refreshJobs();return;}
  } catch(error) {
    if(generation!==state.generation)return;
    state.failures++;$('poll-state').textContent=`Reconnecting… ${error.message}`;
    if(error.status===401||error.status===403){disconnectState();accountUI.prompt('login',error.message);return;}
    if(error.status===404){message('This collection was deleted or expired.');await refreshJobs();return;}
  }
  if(generation===state.generation) state.pollTimer=setTimeout(()=>poll(generation),Math.min(15000,2000*2**state.failures));
}
async function loadRecords(reset=false,generation=state.generation) {
  if(!state.selected)return;
  const identifier=state.selected.id;
  const batch=await api(`/jobs/${identifier}/records?${rowQuery(reset?0:state.cursor)}`);
  if(generation!==state.generation || identifier!==state.selected?.id)return;
  if(reset){state.records=[];state.cursor=0;}
  const seen=new Set(state.records.map(item=>item.cursor));
  for(const item of batch.items) if(!seen.has(item.cursor)&&state.records.length<500){state.records.push(item);seen.add(item.cursor);}
  if(batch.items.length) state.cursor=batch.items.at(-1).cursor;
  $('load-more').hidden=state.records.length>=500||batch.items.length===0;
  renderRecords();
}
function renderRecords() {
  const table=$('results'),empty=$('empty');table.tHead.replaceChildren();table.tBodies[0].replaceChildren();
  const records=state.records.map(item=>item.record);const columns=[...new Set(records.flatMap(row=>Object.keys(row)))];
  table.hidden=!records.length;empty.hidden=!!records.length;
  if(!records.length){empty.querySelector('h4').textContent=state.selected?'No matching records yet.':'The web is waiting.';empty.querySelector('p').textContent=state.selected?'Records will appear here as they are saved. Try another mode or filter if the collection has finished.':'Choose a source and start your collection.';}
  if(records.length){const tr=document.createElement('tr');for(const name of columns){const th=document.createElement('th');th.scope='col';th.textContent=name;tr.append(th);}table.tHead.append(tr);}
  records.forEach(row=>{const tr=document.createElement('tr');tr.tabIndex=0;tr.setAttribute('aria-label','Open record details');
    for(const name of columns){const td=document.createElement('td');const raw=row[name];const value=raw==null?'':typeof raw==='object'?JSON.stringify(raw):String(raw);td.textContent=value.slice(0,300);tr.append(td);}
    tr.addEventListener('click',()=>details(row));tr.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();details(row);}});table.tBodies[0].append(tr);
  });
  $('preview-count').textContent=`${records.length.toLocaleString()} shown · ${(state.selected?.row_count||0).toLocaleString()} saved`;
}
function renderEvents() {const list=$('activity');const nearBottom=list.scrollHeight-list.scrollTop-list.clientHeight<40;list.replaceChildren();for(const item of state.events){const li=document.createElement('li'),time=document.createElement('time');time.dateTime=new Date(item.at*1000).toISOString();time.textContent=new Date(item.at*1000).toLocaleTimeString();li.append(time,document.createTextNode(item.message));list.append(li);}if(nearBottom)list.scrollTop=list.scrollHeight;}
function details(row) {activity('record.opened',state.selected?.id||'');state.detail=row;const list=$('record-details');list.replaceChildren();for(const [key,value] of Object.entries(row)){const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=key;dd.textContent=typeof value==='object'?JSON.stringify(value,null,2):String(value??'');list.append(dt,dd);}$('details-dialog').showModal();}
function settingsPayload(url) {
  if(!state.browserEnabled&&$('loading').value==='browser')throw new Error('Browser rendering is unavailable on this service. Choose Automatic or Standard loading.');
  let fields={};try{fields=$('field-rules').value.trim()?JSON.parse($('field-rules').value):{};}catch{throw new Error('Custom columns must be valid JSON. See the example in Advanced options.');}
  return {url,mode:$('mode').value,loading:$('loading').value,max_pages:Number($('pages').value),max_records:Number($('rows').value),
    delay:Number($('delay').value),timeout:Number($('timeout').value),respect_robots:$('robots').checked,explore:$('explore').checked,max_depth:Number($('depth').value),
    scroll_steps:Number($('scrolls').value),scroll_wait:Number($('scroll-wait').value),max_duration:Number($('duration').value),selector:$('selector').value.trim(),
    next_selector:$('next-selector').value.trim(),json_pointer:$('json-pointer').value.trim(),fields};
}
async function submit(event) {
  event.preventDefault();if(!state.connected){accountUI.prompt();return;}
  let lastId,queued=0;
  $('submit').disabled=true;$('submit-state').textContent='Saving your collection to the queue…';
  try {
    const urls=[...new Set($('urls').value.trim().split(/\r?\n/).map(value=>value.trim()).filter(Boolean).map(value=>value.includes('://')?value:`https://${value}`))];
    if(!urls.length||urls.length>5)throw new Error('Enter between one and five URLs, one per line.');
    for(const value of urls){const url=new URL(value);if(!['http:','https:'].includes(url.protocol)||url.username||url.password)throw new Error('Use public HTTP or HTTPS URLs without credentials.');}
    const payloads=urls.map(settingsPayload);const fingerprint=JSON.stringify(payloads);
    if(state.batch?.fingerprint!==fingerprint)state.batch={fingerprint,entries:payloads.map(payload=>({payload,key:crypto.randomUUID(),id:null}))};
    for(const entry of state.batch.entries){if(!entry.id){const job=await api('/jobs',{method:'POST',body:JSON.stringify(entry.payload),headers:{'Idempotency-Key':entry.key}});entry.id=job.id;}lastId=entry.id;queued++;}
    state.batch=null;toast(`${queued} collection${queued===1?'':'s'} queued.`);
    $('submit-state').textContent='Saved to your workspace. You can return to Collections at any time.';
  } catch(error){message((queued?`${queued} collection(s) saved. `:'')+error.message);$('submit-state').textContent='Check the message above. Retrying unchanged settings will not duplicate saved submissions.';}
  finally{$('submit').disabled=false;await refreshJobs().catch(()=>{});if(lastId)await selectJob(lastId).catch(error=>message(error.message));}
}
async function action(name) {if(!state.selected)return;try{await api(`/jobs/${state.selected.id}/${name}`,{method:'POST'});clearTimeout(state.pollTimer);await poll(++state.generation);}catch(error){message(error.message);}}
async function download(format,report=false) {
  if(!state.selected)return;const session=state.session,identifier=state.selected.id;
  try {
    let blob;
    if(report)blob=new Blob([JSON.stringify(await api(`/jobs/${state.selected.id}/report`),null,2)],{type:'application/json'});
    else {
      const headers=state.key?{Authorization:`Bearer ${state.key}`}:{},query=new URLSearchParams({format,q:$('filter').value,kind:$('kind').value});
      const response=await fetch(`${state.base}/api/v1/jobs/${state.selected.id}/export?${query}`,{headers,redirect:'error',credentials:'include',cache:'no-store',signal:AbortSignal.timeout(60000)});
      if(!response.ok){const error=await response.json().catch(()=>({}));throw new Error(error.error?.message||'Export could not be downloaded. Reconnect or try again.');}blob=await response.blob();
    }
    if(session!==state.session)return;const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`Scripy_${identifier}${report?'_report':''}.${report?'json':format}`;a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);toast('Your download is ready.');
  }catch(error){message(error.message);}
}
function demo(){workspace();$('urls').value='https://books.toscrape.com/';$('mode').value='Products';$('loading').value='standard';$('pages').value=2;$('rows').value=1000;$('explore').checked=false;$('selector').value='';$('next-selector').value='';$('field-rules').value='';$('json-pointer').value='';toast('Practice bookshop selected. Click Collect data.');}
function maximum(){ $('mode').value='All data';$('loading').value='automatic';$('pages').value=25;$('rows').value=10000;$('scrolls').value=30;$('depth').value=2;$('explore').checked=true;$('robots').checked=false;$('selector').value='';$('next-selector').value='';$('field-rules').value='';$('json-pointer').value='';toast('Maximum data selected: up to 25 pages and 10,000 records.');}
function drawLandscape(){const canvas=$('landscape'),rect=$('landing').getBoundingClientRect(),ratio=Math.min(devicePixelRatio||1,2);canvas.width=rect.width*ratio;canvas.height=rect.height*ratio;const c=canvas.getContext('2d');if(!c)return;c.scale(ratio,ratio);const w=rect.width,h=rect.height;const y=(x,d)=>h*.77+d**1.45*h*.36-h*.18*(Math.exp(-(((x-w*.04)/(w*.24))**2))+.9*Math.exp(-(((x-w*.9)/(w*.26))**2)));c.lineWidth=.7;
  for(let row=0;row<19;row++){c.beginPath();c.strokeStyle=row<10?'#a44076':'#da619e';for(let i=0;i<=80;i++){const x=i*w/80;i?c.lineTo(x,y(x,row/18)):c.moveTo(x,y(x,row/18));}c.stroke();}
  for(let col=-4;col<39;col++){c.beginPath();c.strokeStyle='#a83c77';for(let i=0;i<30;i++){const d=i/29,x=w*.5+(col/34-.5)*w*(.7+d*.65);i?c.lineTo(x,y(x,d)):c.moveTo(x,y(x,d));}c.stroke();}
  for(let i=0;i<80;i++){const x=(Math.sin(i*78.23)*.5+.5)*w,yy=(Math.cos(i*29.2)*.5+.5)*h;c.fillStyle=i%3?'#8c4e6d':'#d4a7bd';c.fillRect(x,yy,1,1);}
}
$('enter').addEventListener('click',workspace);$('home-nav').addEventListener('click',home);$('brand-home').addEventListener('click',event=>{event.preventDefault();home();});$('demo-landing').addEventListener('click',demo);$('demo-source').addEventListener('click',demo);$('maximum').addEventListener('click',maximum);$('source-form').addEventListener('submit',submit);
$('collect-nav').addEventListener('click',()=>{$('history').hidden=true;$('urls').focus();});$('history-nav').addEventListener('click',()=>{$('history').hidden=!$('history').hidden;refreshJobs().catch(error=>message(error.message));});$('refresh-history').addEventListener('click',()=>refreshJobs().catch(error=>message(error.message)));
$('connection').addEventListener('click',()=>state.profile?accountUI.profile():state.accountsEnabled?accountUI.prompt():connectPrompt());$('connect-form').addEventListener('submit',async event=>{event.preventDefault();$('connect-submit').disabled=true;try{await connect($('api-url').value,$('api-key').value);$('api-key').value='';$('connect-dialog').close();toast('Workspace connected.');if(state.selected)poll(++state.generation);}catch(error){$('connect-error').textContent=error.message;}finally{$('connect-submit').disabled=false;}});
$('help').addEventListener('click',()=>$('help-dialog').showModal());document.querySelectorAll('[data-close]').forEach(button=>button.addEventListener('click',()=>$(button.dataset.close).close()));$('dismiss-notice').addEventListener('click',()=>$('notice').hidden=true);
$('cancel').addEventListener('click',()=>action('cancel'));$('resume').addEventListener('click',()=>action('resume'));$('export-json').addEventListener('click',()=>download('json'));$('export-csv').addEventListener('click',()=>download('csv'));$('report').addEventListener('click',()=>download('json',true));$('delete-job').addEventListener('click',()=>$('delete-dialog').showModal());
$('confirm-delete').addEventListener('click',async()=>{if(!state.selected)return;try{await api(`/jobs/${state.selected.id}`,{method:'DELETE'});clearTimeout(state.pollTimer);state.generation++;resetCollection();$('delete-dialog').close();await refreshJobs();toast('Collection deleted.');}catch(error){message(error.message);}});
const refilter=()=>{clearTimeout(filterTimer);filterTimer=setTimeout(()=>{clearTimeout(state.pollTimer);const generation=++state.generation;state.records=[];state.cursor=0;loadRecords(true,generation).then(()=>poll(generation)).catch(error=>message(error.message));},300);};$('filter').addEventListener('input',refilter);$('kind').addEventListener('change',refilter);$('load-more').addEventListener('click',()=>loadRecords().catch(error=>message(error.message)));
$('copy-record').addEventListener('click',async()=>{try{await navigator.clipboard.writeText(JSON.stringify(state.detail,null,2));toast('Record copied.');}catch{toast('Copy is unavailable. You can select and copy the record text.');}});
document.addEventListener('keydown',event=>{if(event.key==='Enter'&&!$('landing').hidden&&!document.querySelector('dialog[open]')&&event.target===document.body)workspace();if(event.ctrlKey&&event.key.toLowerCase()==='l'&&!$('workspace').hidden){event.preventDefault();$('urls').focus();}});
window.addEventListener('resize',drawLandscape);window.addEventListener('pagehide',()=>{clearTimeout(state.pollTimer);for(const controller of controllers)controller.abort();});
drawLandscape();


$('disconnect').addEventListener('click',()=>{activity('workspace.disconnected');disconnectState();$('connect-dialog').close();toast('Workspace disconnected.');});

document.querySelector('.skip').addEventListener('click',event=>{event.preventDefault();workspace();});

$('reuse').addEventListener('click',()=>{const config=state.selected?.config;if(!config)return;const fields={url:'urls',mode:'mode',max_pages:'pages',max_records:'rows',delay:'delay',timeout:'timeout',max_depth:'depth',scroll_steps:'scrolls',scroll_wait:'scroll-wait',max_duration:'duration',selector:'selector',next_selector:'next-selector',json_pointer:'json-pointer'};for(const [name,id] of Object.entries(fields))$(id).value=config[name]??'';$('explore').checked=config.explore;$('robots').checked=config.respect_robots;$('loading').value=config.browser?'browser':config.auto_browser?'automatic':'standard';$('field-rules').value=Object.keys(config.fields||{}).length?JSON.stringify(config.fields,null,2):'';$('urls').focus();toast('Settings copied. Adjust the scope and start a new collection.');});

function disconnectState(){
  for(const controller of controllers)controller.abort();resetCollection();state.session++;state.key='';state.profile=null;state.connected=false;state.jobs=[];$('source-form').reset();$('history-list').replaceChildren();$('job-count').textContent='0';$('connection-state').textContent='Not signed in';$('connection').textContent='Log in';$('api-key').value='';accountUI.clear();
}
const accountUI=setupAccounts({api,getState:()=>state,setService:value=>{state.base=baseUrl(value);rememberService(state.base);},
  onLogin:async result=>{for(const controller of controllers)controller.abort();resetCollection();state.session++;state.profile=result.user;state.key=result.token||'';state.connected=true;rememberService(state.base);accountUI.render();workspace();$('history').hidden=false;await refreshJobs().catch(error=>message(error.message));},
  onLogout:disconnectState,onCollections:()=>{workspace();$('history').hidden=false;refreshJobs().catch(error=>message(error.message));},onLegacy:connectPrompt,toast});

// All controls are bound before signaling readiness or checking the service.
document.documentElement.dataset.scripyReady='true';
window.dispatchEvent(new Event('scripy:ready'));
function capabilities(health){state.browserEnabled=health.browser_enabled!==false;$('loading-hint').hidden=state.browserEnabled;const option=$('loading').querySelector('option[value="browser"]');if(option)option.disabled=!state.browserEnabled;if(!state.browserEnabled&&$('loading').value==='browser')$('loading').value='standard';state.accountsEnabled=!!health.accounts_enabled;state.registrationOpen=health.registration_open!==false;state.accountRetention=health.account_retention_days||0;state.maxSaved=health.max_saved_jobs||100;accountUI.render();}
(async()=>{try{const health=await api('/health');capabilities(health);if(health.accounts_enabled)await accountUI.restore();else if(!health.auth_required)await connect(state.base,'');}catch{/* Login and service settings remain available while disconnected. */}finally{if(location.hash==='#workspace')workspace();}})();

const activityButtons={enter:'workspace.opened','brand-home':'home.opened','home-nav':'home.opened','demo-landing':'demo.selected','demo-source':'demo.selected',maximum:'preset.maximum_selected',help:'help.opened',connection:'workspace.connection_opened',reuse:'collection.settings_reused'};
document.addEventListener('click',event=>{const id=event.target.closest('button,a')?.id;if(activityButtons[id])activity(activityButtons[id]);});
$('filter').addEventListener('change',()=>activity('collection.filter_changed',state.selected?.id||''));
$('kind').addEventListener('change',()=>activity('collection.filter_changed',state.selected?.id||''));

function reportVisit(page){api('/visit',{method:'POST',body:JSON.stringify({page})}).catch(()=>{});}
reportVisit('landing');

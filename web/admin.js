import {apiBase} from './config.js';

const $=id=>document.getElementById(id);
const state={base:apiBase||location.origin,token:'',expires:0,rows:[],userLabels:{},before:null,timer:null,generation:0,failures:0};
$('admin-service').value=state.base;
const titles={'user.registered':'User registered','user.login':'User signed in','user.logout':'User signed out','user.password_changed':'Password updated','user.recovered':'Account recovered','user.local_collections_imported':'Earlier collections imported','site.visit_reported':'Page visit (browser-reported)','site.viewed':'Website opened','admin.login':'Owner sign-in','admin.logout':'Owner signed out','admin.access_denied':'Admin access denied','admin.page_viewed':'Admin page opened','collection.created':'Collection submitted','collection.finished':'Collection worker finished','collection.deleted':'Collection deleted','collection.stop_requested':'Stop requested','collection.resumed':'Collection resumed','collection.export_started':'Collection export started','collection.report_viewed':'Collection report viewed','site.activity':'Browser-reported action','admin.audit_export_started':'Audit export started'};
function notice(message){$('admin-message').textContent=message;$('admin-message').hidden=!message;}
function service(value){const url=new URL(value);if(!['http:','https:'].includes(url.protocol)||url.username||url.password||url.pathname!=='/'||url.search||url.hash)throw new Error('Use a service origin without a path or credentials.');if(location.protocol==='https:'&&url.protocol!=='https:')throw new Error('Use an HTTPS collection service.');return url.origin;}
async function request(path,options={}){
  const headers=new Headers(options.headers);if(state.token)headers.set('Authorization',`Bearer ${state.token}`);if(options.body)headers.set('Content-Type','application/json');
  let response;try{response=await fetch(`${state.base}/api/v1/admin${path}`,{...options,headers,credentials:'omit',cache:'no-store',redirect:'error',signal:AbortSignal.timeout(options.blob?60000:15000)});}catch{throw new Error('The service could not be reached. Check its address and keep the local launcher running.');}
  if(!response.ok){const data=await response.json().catch(()=>({}));const error=new Error(data.error?.message||`Request failed (${response.status}).`);error.status=response.status;throw error;}
  return response.status===204?null:options.blob?response.blob():response.json();
}
function lock(message=''){
  clearTimeout(state.timer);state.generation++;state.token='';state.expires=0;state.rows=[];state.userLabels={};state.before=null;
  $('admin-events').replaceChildren();$('admin-detail-fields').replaceChildren();$('admin-details').close();$('admin-key').value='';$('admin-dashboard').hidden=true;$('admin-login').hidden=false;$('admin-logout').hidden=true;notice(message);
  for(const id of ['admin-requests','admin-failures','admin-records','admin-workspaces','admin-users'])$(id).textContent='—';
  $('admin-retention').textContent='';$('admin-job-states').textContent='';$('admin-worker').textContent='Checking worker';options('admin-action',[],'All actions');options('admin-actor',[],'All actors');
}
function query(before=0){const seconds=Number($('admin-range').value);return new URLSearchParams({before,limit:100,since:seconds?Math.floor(Date.now()/1000)-seconds:0,action:$('admin-action').value,actor:$('admin-actor').value,failures:$('admin-only-failures').checked});}
function options(id,values,label){const select=$(id),selected=select.value;select.replaceChildren(...['',...values].map(value=>new Option(value?(titles[value]||value):label,value)));if(values.includes(selected))select.value=selected;}
function overview(data){
  state.userLabels=data.user_labels||{};$('admin-users').textContent=(data.users||0).toLocaleString();
  $('admin-requests').textContent=data.events_24h.toLocaleString();$('admin-failures').textContent=data.failures_24h.toLocaleString();$('admin-records').textContent=data.records.toLocaleString();$('admin-workspaces').textContent=data.workspaces.toLocaleString();
  $('admin-job-states').textContent=Object.entries(data.jobs).map(([status,count])=>`${count} ${status}`).join(' · ')||'No collections yet.';
  $('admin-worker').textContent=data.worker_ready?'Worker online':'Worker offline';$('admin-worker').className=`status ${data.worker_ready?'succeeded':'failed'}`;
  $('admin-retention').textContent=`Logs are retained for up to ${data.audit_retention_days} days or ${data.audit_event_cap.toLocaleString()} events, whichever is reached first. ${data.oldest_event?'Oldest retained event: '+new Date(data.oldest_event*1000).toLocaleString()+'.':''}`;
  options('admin-action',data.actions,'All actions');options('admin-actor',data.actors,'All actors');for(const option of $('admin-actor').options)if(state.userLabels[option.value])option.textContent=state.userLabels[option.value]+' (account)';
}
function outcome(row){if(!row.status)return 'Not yet confirmed';if(row.status>=400)return `Failed · ${row.status}`;return row.details.outcome?`${row.details.outcome} · ${row.status}`:`Accepted · ${row.status}`;}
function details(row){const list=$('admin-detail-fields');list.replaceChildren();for(const [name,value] of Object.entries(row)){const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=name;dd.textContent=name==='at'?new Date(value*1000).toLocaleString():typeof value==='object'?JSON.stringify(value,null,2):String(value);list.append(dt,dd);}$('admin-details').showModal();}
function render(){
  const body=$('admin-events');body.replaceChildren();for(const row of state.rows){const tr=document.createElement('tr');tr.tabIndex=0;tr.setAttribute('aria-label','Open activity details');
    const action=row.action==='site.activity'?`${row.details.activity||'Browser action'} (reported)`:(titles[row.action]||row.action);
    for(const value of [new Date(row.at*1000).toLocaleString(),action,state.userLabels[row.actor]||row.actor,outcome(row),row.peer||'—',row.resource?row.resource.slice(0,12):'—']){const td=document.createElement('td');td.textContent=value;tr.append(td);}
    tr.addEventListener('click',()=>details(row));tr.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();details(row);}});body.append(tr);
  }$('admin-empty').hidden=!!state.rows.length;$('admin-count').textContent=`${state.rows.length.toLocaleString()} shown · export includes all matching retained events`;$('admin-older').hidden=!state.before||state.rows.length>=500;
}
async function refresh(reset=false){
  clearTimeout(state.timer);if(!state.token)return;const generation=++state.generation;
  if(Date.now()/1000>=state.expires){lock('Your owner session expired. Sign in again.');return;}
  try{const [summary,batch]=await Promise.all([request('/summary'),request('/events?'+query())]);if(generation!==state.generation)return;
    overview(summary);const merged=new Map((reset?[]:state.rows).map(row=>[row.id,row]));for(const row of batch.events)merged.set(row.id,row);state.rows=[...merged.values()].sort((a,b)=>b.id-a.id).slice(0,500);if(reset||state.before===null)state.before=batch.next_before;
    state.failures=0;render();$('admin-live-status').textContent=`Live · updated ${new Date().toLocaleTimeString()}`;$('admin-expires').textContent=`Session expires ${new Date(state.expires*1000).toLocaleTimeString()}`;
  }catch(error){if(generation!==state.generation)return;if(error.status===401||error.status===403){lock(error.message);return;}state.failures++;$('admin-live-status').textContent='Reconnecting…';notice(error.message);}
  if(generation===state.generation)state.timer=setTimeout(()=>refresh(),Math.min(60000,10000*2**state.failures));
}
$('admin-login-form').addEventListener('submit',async event=>{event.preventDefault();$('admin-signin').disabled=true;notice('');try{state.base=service($('admin-service').value);const key=$('admin-key').value;$('admin-key').value='';const session=await request('/session',{method:'POST',body:JSON.stringify({key})});state.token=session.token;state.expires=session.expires;$('admin-login').hidden=true;$('admin-dashboard').hidden=false;$('admin-logout').hidden=false;await refresh(true);}catch(error){notice(error.message);}finally{$('admin-key').value='';$('admin-signin').disabled=false;}});
$('admin-logout').addEventListener('click',async()=>{try{await request('/logout',{method:'POST'});lock('Signed out.');}catch{lock('Signed out of this tab. The server session will expire automatically within one hour.');}});
$('admin-refresh').addEventListener('click',()=>refresh());for(const id of ['admin-range','admin-action','admin-actor','admin-only-failures'])$(id).addEventListener('change',()=>{state.before=null;refresh(true);});
$('admin-older').addEventListener('click',async()=>{if(!state.before)return;const generation=state.generation;$('admin-older').disabled=true;try{const batch=await request('/events?'+query(state.before));if(generation!==state.generation)return;const rows=new Map(state.rows.map(row=>[row.id,row]));for(const row of batch.events)rows.set(row.id,row);state.rows=[...rows.values()].sort((a,b)=>b.id-a.id).slice(0,500);state.before=batch.next_before;render();}catch(error){notice(error.message);}finally{$('admin-older').disabled=false;}});
$('admin-export').addEventListener('click',async()=>{try{const params=query();params.delete('before');params.delete('limit');const session=state.token;const blob=await request('/export?'+params,{blob:true});if(!session||session!==state.token)return;const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='scripy-security-audit.jsonl';link.click();setTimeout(()=>URL.revokeObjectURL(url),10000);notice('Audit export downloaded. Keep it private.');}catch(error){notice(error.message);}});
$('admin-close-details').addEventListener('click',()=>$('admin-details').close());window.addEventListener('pagehide',()=>{clearTimeout(state.timer);state.token='';});

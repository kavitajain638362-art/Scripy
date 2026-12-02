import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const ids=[...readFileSync(new URL('../web/index.html',import.meta.url),'utf8').matchAll(/\bid="([^"]+)"/g)].map(match=>match[1]);
const source=readFileSync(new URL('../web/accounts.js',import.meta.url),'utf8').replace('export function setupAccounts','function setupAccounts');
async function recoveryWithBlockedCookies(failFallback=false,wrongCookie=false){
  const elements=new Map(ids.map(id=>[id,{value:'',textContent:'',open:false,listeners:{},addEventListener(name,callback){this.listeners[name]=callback;},showModal(){this.open=true;},close(){this.open=false;this.listeners.close?.();}}]));
  const state={base:'http://localhost:8002',key:'',profile:null,registrationOpen:true},calls=[];
  const context=vm.createContext({document:{getElementById:id=>elements.get(id),addEventListener(){}},location:{origin:state.base},URL,setTimeout,clearTimeout,Blob});
  const setup=vm.runInContext(source+'\nsetupAccounts;',context);
  let accepted;
  const user={id:'test-user',username:'testuser'},expires=Date.now()/1000+86400;
  const ui=setup({getState:()=>state,setService:value=>state.base=value,toast(){},onLegacy(){},onCollections(){},onLogout(){},onLogin:async result=>{accepted=result;state.profile=result.user;state.key=result.token||'';},api:async(path,options)=>{
    const body=options?.body?JSON.parse(options.body):null;calls.push({path,body});
    if(path==='/auth/recover')return {user,expires,recovery_code:'rotated-private-recovery-code'};
    if(path==='/auth/session')return wrongCookie?{authenticated:true,user:{id:'a-different-user'},expires}:{authenticated:false};
    if(path==='/auth/login'){if(failFallback)throw new Error('Sign-in is busy.');return {user,expires,token:'tab-only-token'};}
    throw new Error('Unexpected request');
  }});
  ui.prompt('recover');elements.get('auth-username').value='testuser';elements.get('auth-password').value='A new private test passphrase';elements.get('auth-confirm').value='A new private test passphrase';elements.get('auth-recovery').value='previous-recovery-code';
  await elements.get('auth-form').listeners.submit({preventDefault(){}});
  const login=calls.find(call=>call.path==='/auth/login');
  assert.ok(login);assert.equal(login.body.session_mode,'token');assert.equal('recovery_code' in login.body,false,'Recovery-only fields must not break the fallback login');
  assert.equal(elements.get('recovery-dialog').open,true,'A rotated recovery code must remain available even if subsequent sign-in fails');
  assert.equal(elements.get('recovery-value').value,'rotated-private-recovery-code');
  assert.equal(elements.get('auth-password').value,'');assert.equal(elements.get('auth-recovery').value,'');
  if(failFallback)assert.match(elements.get('auth-error').textContent,/account was updated/);
  else {assert.equal(accepted.token,'tab-only-token');assert.equal(accepted.recovery_code,'rotated-private-recovery-code');}
  ui.clear();
}
await recoveryWithBlockedCookies();await recoveryWithBlockedCookies(true);await recoveryWithBlockedCookies(false,true);
console.log('Account UI regressions passed: blocked cookies, mismatched cookie identity, and preservation of recovery codes after sign-in errors.');

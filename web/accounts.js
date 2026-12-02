export function setupAccounts({api,getState,setService,onLogin,onLogout,onCollections,onLegacy,toast}) {
  const $=id=>document.getElementById(id);
  let mode='login',recovery='',expires=0,expiryTimer;
  let channel=null,checking=false;
  try{if(typeof BroadcastChannel==='function')channel=new BroadcastChannel('scripy-accounts');}catch{/* Session checks still work where cross-tab messages are unavailable. */}
  const notify=message=>channel?.postMessage(message);
  if(channel)channel.onmessage=event=>{const state=getState(),message=event.data||{};if(!state.profile)return;const revoked=message.type==='credentials_updated'&&message.userId===state.profile.id;const changed=!state.key&&(message.type==='signed_out'||message.type==='account_changed'&&message.userId!==state.profile.id);if(revoked||changed){onLogout();prompt('login','Your session changed in another tab. Log in again to open your collections.');}};
  function sessionMode(){const state=getState();return state.base===location.origin&&!(state.profile&&state.key)?'browser':'token';}
  function rememberAvailability(){try{const cross=new URL($('auth-service').value||getState().base).origin!==location.origin;$('auth-remember').disabled=cross;if(cross)$('auth-remember').checked=false;$('auth-session-hint').hidden=!cross;}catch{/* The form validates an incomplete service address on submit. */}}
  function armExpiry(value){clearTimeout(expiryTimer);expires=value||0;if(expires)expiryTimer=setTimeout(expire,Math.max(0,expires*1000-Date.now()));}
  function expire(){if(getState().profile){onLogout();prompt('login','Your session expired. Log in to return to your collections.');}}
  function render(){const state=getState(),user=state.profile;$('landing-login').textContent=user?user.username:state.accountsEnabled===false?'Connect':'Log in';$('landing-signup').hidden=!!user||state.registrationOpen===false;$('auth-to-signup').hidden=mode!=='login'||state.registrationOpen===false;if(user){$('connection').textContent='My account';$('connection-state').textContent='Signed in as '+user.username;}}
  function prompt(next='login',message='') {
    if(getState().accountsEnabled===false){onLegacy();return;}if(getState().profile&&next==='login'){profile();return;}
    mode=next;const signup=mode==='signup',recover=mode==='recover';
    $('auth-title').textContent=signup?'Make it yours.':recover?'Get your account back.':'Welcome back.';
    $('auth-description').textContent=signup?'Create your own account. Your collections stay private and come back when you log in.':recover?'Use the recovery code you saved when creating your account.':'Log in to find your saved collections, wherever you left them.';
    $('auth-submit').textContent=signup?'Create account':recover?'Reset password':'Log in';
    $('auth-password-label').textContent=recover?'New password':'Password';$('auth-password').value='';$('auth-confirm').value='';$('auth-recovery').value='';
    $('auth-password').minLength=signup||recover?15:1;$('auth-password').autocomplete=signup||recover?'new-password':'current-password';
    $('auth-confirm-field').hidden=!(signup||recover);$('auth-confirm').required=signup||recover;$('auth-password-hint').hidden=!(signup||recover);
    $('auth-recovery-field').hidden=!recover;$('auth-recovery').required=recover;$('auth-to-login').hidden=mode==='login';$('auth-to-recover').hidden=mode!=='login';
    $('auth-error').textContent=message;$('auth-service').value=getState().base;rememberAvailability();render();if(!$('auth-dialog').open)$('auth-dialog').showModal();
  }
  function profile(){const state=getState();if(!state.profile){prompt();return;}$('account-username').textContent=state.profile.username;$('account-error').textContent='';$('account-retention').textContent=state.accountRetention?`Collections are retained for ${state.accountRetention} days. Export anything you need to keep longer.`:`Collections stay saved until you delete them. You can keep up to ${state.maxSaved||100} collections.`;if(!$('account-dialog').open)$('account-dialog').showModal();}
  function showRecovery(code){recovery=code;$('recovery-value').value=code;$('recovery-dialog').showModal();}
  async function accept(result){armExpiry(result.expires);await onLogin(result);render();if(!result.token)notify({type:'account_changed',userId:result.user.id});}
  $('auth-form').addEventListener('submit',async event=>{
    event.preventDefault();$('auth-submit').disabled=true;$('auth-error').textContent='';
    const password=$('auth-password').value,confirm=$('auth-confirm').value,code=$('auth-recovery').value;
    let pendingRecovery='';
    try {
      if(mode!=='login'&&password!==confirm)throw new Error('The two passwords do not match.');
      if(mode!=='login'&&password.length<15)throw new Error('Use a passphrase of at least 15 characters.');
      setService($('auth-service').value);rememberAvailability();
      const payload={username:$('auth-username').value,password,remember:$('auth-remember').checked,session_mode:sessionMode()};
      if(mode==='recover')payload.recovery_code=code;
      $('auth-password').value='';$('auth-confirm').value='';$('auth-recovery').value='';
      let tabOnly=payload.session_mode==='token';let result=await api('/auth/'+(mode==='signup'?'register':mode==='recover'?'recover':'login'),{method:'POST',body:JSON.stringify(payload)});
      pendingRecovery=result.recovery_code||'';
      // Some browsers block cookies. Keep that sign-in usable within this tab.
      const cookieSession=payload.session_mode==='browser'?await api('/auth/session',{withoutAuthorization:true}):null;
      if(payload.session_mode==='browser'&&(!cookieSession.authenticated||cookieSession.user?.id!==result.user.id||cookieSession.expires<result.expires-1)){
        const fallback=await api('/auth/login',{method:'POST',body:JSON.stringify({username:payload.username,password:payload.password,remember:payload.remember,session_mode:'token'})});
        result={...result,...fallback};tabOnly=true;
      }
      await accept(result);$('auth-dialog').close();
      if(mode==='recover')notify({type:'credentials_updated',userId:result.user.id});
      if(result.recovery_code){showRecovery(result.recovery_code);pendingRecovery='';}else toast(tabOnly?'Signed in for this tab. Your collections stay saved when you log in again.':'Welcome back, '+result.user.username+'.');
    }catch(error){$('auth-error').textContent=pendingRecovery?'Your account was updated, but sign-in did not finish: '+error.message:error.message;if(pendingRecovery)showRecovery(pendingRecovery);}finally{$('auth-password').value='';$('auth-confirm').value='';$('auth-recovery').value='';$('auth-submit').disabled=false;}
  });
  $('landing-login').addEventListener('click',()=>prompt());$('landing-signup').addEventListener('click',()=>prompt('signup'));
  $('auth-service').addEventListener('input',rememberAvailability);
  $('auth-to-signup').addEventListener('click',()=>prompt('signup'));$('auth-to-login').addEventListener('click',()=>prompt());$('auth-to-recover').addEventListener('click',()=>prompt('recover'));
  $('auth-legacy').addEventListener('click',()=>{$('auth-dialog').close();onLegacy();});
  $('account-logout').addEventListener('click',async()=>{const cookieMode=!getState().key;try{await api('/auth/logout',{method:'POST'});clearTimeout(expiryTimer);onLogout();if(cookieMode)notify({type:'signed_out'});render();$('account-dialog').close();toast('Logged out. Your saved collections are still in your account.');}catch(error){$('account-error').textContent='Could not complete sign-out: '+error.message;}});
  $('account-collections').addEventListener('click',()=>{$('account-dialog').close();onCollections();});
  $('password-form').addEventListener('submit',async event=>{event.preventDefault();const current=$('password-current').value,next=$('password-new').value;$('password-current').value='';$('password-new').value='';try{const result=await api('/auth/password',{method:'POST',body:JSON.stringify({current_password:current,new_password:next,session_mode:sessionMode()})});await accept(result);notify({type:'credentials_updated',userId:result.user.id});$('account-error').textContent='Password updated. Other sessions have been signed out.';}catch(error){$('account-error').textContent=error.message;}});
  $('recovery-replace-form').addEventListener('submit',async event=>{event.preventDefault();const password=$('recovery-current').value;$('recovery-current').value='';try{const result=await api('/auth/recovery-code',{method:'POST',body:JSON.stringify({current_password:password})});showRecovery(result.recovery_code);}catch(error){$('account-error').textContent=error.message;}});
  $('import-local-form').addEventListener('submit',async event=>{event.preventDefault();const key=$('import-owner-key').value;$('import-owner-key').value='';try{const result=await api('/auth/import-local',{method:'POST',body:JSON.stringify({owner_key:key})});$('account-error').textContent=`Imported ${result.imported_jobs} earlier collections into your account.`;onCollections();}catch(error){$('account-error').textContent=error.message;}});
  $('recovery-save').addEventListener('click',()=>{if(!recovery)return;const blob=new Blob([`Scripy account: ${getState().profile?.username||''}\nRecovery code: ${recovery}\nKeep this private. It can reset your password.\n`],{type:'text/plain'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='scripy-recovery-code.txt';a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);});
  $('recovery-done').addEventListener('click',()=>$('recovery-dialog').close());$('recovery-dialog').addEventListener('close',()=>{recovery='';$('recovery-value').value='';});
  $('account-dialog').addEventListener('close',()=>{for(const id of ['password-current','password-new','recovery-current','import-owner-key'])$(id).value='';});
  $('auth-dialog').addEventListener('close',()=>{for(const id of ['auth-password','auth-confirm','auth-recovery'])$(id).value='';});
  document.addEventListener('visibilitychange',async()=>{if(document.visibilityState!=='visible'||!getState().profile||checking)return;if(expires&&Date.now()/1000>=expires){expire();return;}checking=true;const userId=getState().profile.id,token=getState().key;try{const session=await api('/auth/session');if(getState().profile?.id===userId&&getState().key===token&&(!session.authenticated||session.user.id!==userId)){onLogout();prompt('login','Your session changed. Log in to return to your collections.');}}catch{/* A temporary outage does not erase the account; later requests recheck authorization. */}finally{checking=false;}});
  return {prompt,profile,render,async restore(){const result=await api('/auth/session');if(result.authenticated)await accept(result);return result.authenticated;},clear(){clearTimeout(expiryTimer);expires=0;recovery='';$('recovery-value').value='';$('account-username').textContent='';$('account-error').textContent='';$('auth-username').value='';for(const id of ['account-dialog','recovery-dialog'])if($(id).open)$(id).close();render();}};
}

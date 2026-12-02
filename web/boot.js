/* Keep a failed application startup visible instead of leaving silent buttons. */
(() => {
  const notice = document.getElementById('startup-notice');
  const title = document.getElementById('startup-title');
  const message = document.getElementById('startup-message');
  const action = document.getElementById('startup-action');
  let timer;
  const ready = () => document.documentElement.dataset.scripyReady === 'true';
  function explain() {
    if (ready()) return;
    notice.hidden = false;
    notice.setAttribute('role', 'alert');
    if (location.protocol === 'file:') {
      title.textContent = 'Open Scripy through its launcher';
      message.textContent = 'Opening index.html directly cannot start the collection service. Run start_web.bat, then open the local website below.';
      action.href = 'http://127.0.0.1:8000/';
      action.textContent = 'Open local Scripy';
    } else {
      title.textContent = 'The page could not finish starting';
      message.textContent = 'A required page file could not load. Reload the page. If you are running locally, keep the Scripy launcher running.';
      action.href = location.href;
      action.textContent = 'Reload Scripy';
    }
  }
  function finish() {
    clearTimeout(timer);
    notice.hidden = true;
  }
  window.addEventListener('scripy:ready', finish, { once: true });
  window.addEventListener('error', explain, true);
  document.addEventListener('click', event => {
    if (!ready() && event.target.closest('button')) explain();
  }, true);
  if (ready()) finish();
  else if (location.protocol === 'file:') explain();
  else timer = setTimeout(explain, 8000);
})();

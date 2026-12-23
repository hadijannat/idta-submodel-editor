// The sign-in service returns here. Hand the answer to the Studio window and leave no trace.
const answer = location.search;
history.replaceState(null, '', location.pathname);
new BroadcastChannel('studio-sign-in').postMessage(answer);
window.close();

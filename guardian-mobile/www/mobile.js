'use strict';
/* mobile.js - first-run permission onboarding for the Android build.
   No-op on desktop/web preview (where permissions aren't needed). Runs after
   renderer.js so window.guardian and the views exist. */
(function () {
  var DONE_KEY = 'guardian_onboarded_v1';

  function showView(id) {
    var views = document.querySelectorAll('.view');
    for (var i = 0; i < views.length; i++) views[i].classList.remove('active');
    var v = document.getElementById(id);
    if (v) v.classList.add('active');
  }

  function markDone() {
    try { localStorage.setItem(DONE_KEY, '1'); } catch (_) {}
  }

  function finish() {
    markDone();
    showView('view-start');
  }

  async function maybeOnboard() {
    var g = window.guardian;
    if (!g || !g.isNative) return;            // only on a real device
    var alreadyDone = false;
    try { alreadyDone = localStorage.getItem(DONE_KEY) === '1'; } catch (_) {}

    // If permissions are already granted, never show the screen.
    try {
      var st = await g.checkPermissions();
      if (st && st.granted) { markDone(); return; }
    } catch (_) {}

    if (alreadyDone) return;                   // user chose "Not now" before — don't nag

    showView('view-onboard');

    var grant = document.getElementById('btn-grant');
    var skip = document.getElementById('btn-skip-perms');
    if (grant) {
      grant.addEventListener('click', async function () {
        grant.disabled = true;
        var core = grant.querySelector('.scan-btn-core');
        var label = core ? core.textContent : '';
        if (core) core.textContent = 'Requesting\u2026';
        try { await g.requestPermissions(); } catch (_) {}
        if (core) core.textContent = label || 'Allow & continue';
        grant.disabled = false;
        finish();
      });
    }
    if (skip) skip.addEventListener('click', finish);
  }

  if (document.readyState === 'loading') {
    window.addEventListener('DOMContentLoaded', function () { setTimeout(maybeOnboard, 0); });
  } else {
    setTimeout(maybeOnboard, 0);
  }
})();

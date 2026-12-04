/* ============================================================================
   INVESTOR — cloud data sync (Phase 1a).

   Routes the user's per-browser data (the app's own BACKUP_KEYS: holdings,
   watchlist, alerts, settings, cash, compare and the chart/indicator configs)
   through the EXISTING Supabase `user_settings` RLS table, so it persists to the
   account and syncs across devices — instead of living only in this browser.

   Design (fail-safe, additive, zero change to existing app logic):
     * Source of truth = the user's `user_settings.settings` JSON blob.
     * One hook: we wrap localStorage.setItem/removeItem so any write to a watched
       key schedules a debounced push. No save-site in app.js is modified.
     * On login: pull the cloud blob. If it has data, apply it (and reload once if
       it actually differs, so values read at parse time — e.g. chart configs —
       re-init correctly). If the account has NO cloud row yet, migrate whatever
       is in this browser UP (first-run; never wipes local data).
     * On logout: clear the watched keys from this browser (per-user isolation).
     * EVERY Supabase call is guarded. If `user_settings` is absent, RLS blocks it,
       the user is logged out, or the network fails, we log a warning and fall
       back to exactly today's localStorage-only behaviour. This can never break
       the app. No secrets are handled here; it reuses window.sb from auth.js.

   Load order (index.html): supabase SDK -> auth.js -> app.js -> data-sync.js.
   auth.js calls window.onInvestorLogin / window.onInvestorLogout, which we define.
   Not synced here: the trading journal (stored in IndexedDB) — a later increment.
   ============================================================================ */
(function () {
  "use strict";

  // The app's own authoritative list (exposed by app.js). Fallback keeps this
  // module working even if that export is missing; keep the two in step.
  var KEYS = (window.INV_BACKUP_KEYS && window.INV_BACKUP_KEYS.length)
    ? window.INV_BACKUP_KEYS.slice()
    : ["holdings", "watch", "alerts", "settings", "cash", "compare",
       "emaCfg", "rsiCfg", "macdCfg", "bbCfg", "stCfg", "indProfiles", "taCfg", "pwCats"];

  var RELOAD_GUARD = "inv_cloud_synced";   // sessionStorage: prevents reload loops
  var applying = false;                    // true while writing cloud -> local
  var pushTimer = null;

  function sb() { return window.sb || null; }
  function uid() { return (window.investorUser && window.investorUser.id) || null; }

  // Snapshot the watched keys as a {key: rawString} blob.
  function snapshot() {
    var blob = {};
    KEYS.forEach(function (k) {
      try { var v = localStorage.getItem(k); if (v != null) blob[k] = v; } catch (e) { /* ignore */ }
    });
    return blob;
  }

  // Write a cloud blob into localStorage. Returns true if anything changed.
  function applyBlob(blob) {
    if (!blob || typeof blob !== "object") return false;
    var changed = false;
    applying = true;
    try {
      KEYS.forEach(function (k) {
        if (!Object.prototype.hasOwnProperty.call(blob, k)) return;
        var v = blob[k];
        if (typeof v !== "string") return;
        try {
          if (localStorage.getItem(k) !== v) { localStorage.setItem(k, v); changed = true; }
        } catch (e) { /* storage full / blocked: skip this key */ }
      });
    } finally { applying = false; }
    return changed;
  }

  function pushNow() {
    var c = sb(), id = uid();
    if (!c || !id) return;
    try {
      c.from("user_settings")
        .upsert({ user_id: id, settings: snapshot(), updated_at: new Date().toISOString() },
                { onConflict: "user_id" })
        .then(function (r) { if (r && r.error) console.warn("[sync] push:", r.error.message); });
    } catch (e) { console.warn("[sync] push failed:", e); }
  }

  function schedulePush() {
    if (applying || !uid()) return;
    clearTimeout(pushTimer);
    pushTimer = setTimeout(pushNow, 800);   // debounce bursts of writes
  }

  // ── The single hook: observe writes to watched keys (every save-site flows
  //    through localStorage, so nothing in app.js needs editing). ────────────
  try {
    var _set = localStorage.setItem.bind(localStorage);
    var _rem = localStorage.removeItem.bind(localStorage);
    localStorage.setItem = function (k, v) { _set(k, v); if (!applying && KEYS.indexOf(k) !== -1) schedulePush(); };
    localStorage.removeItem = function (k) { _rem(k); if (!applying && KEYS.indexOf(k) !== -1) schedulePush(); };
  } catch (e) { console.warn("[sync] could not hook storage; staying local-only:", e); }

  function pull() {
    var c = sb(), id = uid();
    if (!c || !id) return;
    try {
      c.from("user_settings").select("settings").eq("user_id", id).maybeSingle().then(function (r) {
        if (r && r.error) { console.warn("[sync] pull:", r.error.message); return; }
        var blob = r && r.data && r.data.settings;
        var hasCloud = blob && typeof blob === "object" && Object.keys(blob).length > 0;
        if (hasCloud) {
          var changed = applyBlob(blob);
          if (changed && !sessionStorage.getItem(RELOAD_GUARD)) {
            try { sessionStorage.setItem(RELOAD_GUARD, "1"); } catch (e) { /* ignore */ }
            location.reload();   // re-init with synced data (covers values read at parse time)
            return;
          }
          try { sessionStorage.setItem(RELOAD_GUARD, "1"); } catch (e) { /* ignore */ }
        } else {
          // First login on this account: migrate this browser's data up. Never wipes local.
          pushNow();
          try { sessionStorage.setItem(RELOAD_GUARD, "1"); } catch (e) { /* ignore */ }
        }
      });
    } catch (e) { console.warn("[sync] pull failed:", e); }
  }

  window.onInvestorLogin = function () { try { pull(); } catch (e) { console.warn("[sync] login:", e); } };
  window.onInvestorLogout = function () {
    try { sessionStorage.removeItem(RELOAD_GUARD); } catch (e) { /* ignore */ }
    applying = true;
    try { KEYS.forEach(function (k) { try { localStorage.removeItem(k); } catch (e) { /* ignore */ } }); }
    finally { applying = false; }
  };

  // Manual handle for debugging / future callers.
  window.InvSync = { pull: pull, push: pushNow, keys: KEYS };
})();

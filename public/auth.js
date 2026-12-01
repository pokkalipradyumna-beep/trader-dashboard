/* ============================================================================
   INVESTOR — authentication + account management (Supabase).
   Loads BEFORE app.js. Gates the whole app behind a verified login and exposes
   `window.sb` (the Supabase client) + `window.investorUser` for the data layer.

   The publishable key below is CLIENT-SAFE by Supabase's design (it is meant to
   ship in the browser); data is protected by Row-Level Security in Postgres, not
   by hiding this key. No password or private data is ever stored in this file.
   ============================================================================ */
(function () {
  "use strict";

  var SB_URL = "https://wvwqkluofxhvnhpbuvif.supabase.co";
  var SB_KEY = "sb_publishable_iwa4e6vWX-6CclAS8beDEg_ycyGlTcK";
  var REDIRECT = location.origin + location.pathname;

  // ── Remember-me aware storage: localStorage (persist across restarts) when
  //    "remember me" is on, sessionStorage (clears on tab close) when off. ─────
  var RK = "inv_remember";
  function remembered() { try { return localStorage.getItem(RK) !== "0"; } catch (e) { return true; } }
  var authStorage = {
    getItem: function (k) { try { return (remembered() ? localStorage : sessionStorage).getItem(k); } catch (e) { return null; } },
    setItem: function (k, v) { try { (remembered() ? localStorage : sessionStorage).setItem(k, v); } catch (e) {} },
    removeItem: function (k) { try { localStorage.removeItem(k); sessionStorage.removeItem(k); } catch (e) {} }
  };

  if (!window.supabase || !window.supabase.createClient) {
    console.error("Supabase SDK not loaded");
    return;
  }
  var sb = window.supabase.createClient(SB_URL, SB_KEY, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, flowType: "pkce", storage: authStorage }
  });
  window.sb = sb;

  // ── Small helpers ───────────────────────────────────────────────────────────
  function el(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]; }); }
  function initials(name, email) {
    var s = (name || "").trim();
    if (s) { var p = s.split(/\s+/); return (p[0][0] + (p[1] ? p[1][0] : "")).toUpperCase(); }
    return ((email || "?")[0] || "?").toUpperCase();
  }
  function msg(box, kind, text) {
    if (!box) return;
    box.className = "auth-msg show " + kind;
    box.innerHTML = text;
  }
  function clearMsg(box) { if (box) box.className = "auth-msg"; }
  function busy(btn, on, label) {
    if (!btn) return;
    if (on) { btn.dataset.lbl = btn.innerHTML; btn.disabled = true; btn.innerHTML = '<span class="auth-spin"></span>' + (label || "Working…"); }
    else { btn.disabled = false; if (btn.dataset.lbl) btn.innerHTML = btn.dataset.lbl; }
  }
  var EYE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg>';
  var EYEOFF = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.9 17.9A10.6 10.6 0 0 1 12 19c-7 0-11-7-11-7a19.8 19.8 0 0 1 5.1-5.9m3.3-1.6A10.6 10.6 0 0 1 12 5c7 0 11 7 11 7a19.8 19.8 0 0 1-2.3 3.3M1 1l22 22"/></svg>';

  // ── Inject the welcome / auth UI ────────────────────────────────────────────
  function injectAuthUI() {
    var screen = el("authScreen");
    if (!screen) return;
    screen.innerHTML =
      '<div class="auth-loader"><span class="auth-spin" style="width:26px;height:26px;border-width:3px"></span>Loading INVESTOR…</div>' +
      '<div class="auth-wrap">' +
      '  <div class="auth-hero">' +
      '    <div class="auth-brand"><span class="auth-logo"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M3 16l5-6 4 3 5-8 4 5"/></svg></span>' +
      '      <div><div class="ab-name">INVESTOR</div><div class="ab-tag">Investor Intelligence System</div></div></div>' +
      '    <h1>Research-grade intelligence for <span class="hl">smarter investing</span>.</h1>' +
      '    <p>Weekly EMA 9/21/50 strategy, a quality + valuation engine, predictive outlook, multi-indicator analysis and commodities — all in one private workspace.</p>' +
      '    <ul class="auth-points">' +
      '      <li>' + okIcon() + 'Your own portfolio, watchlist, alerts & journal</li>' +
      '      <li>' + okIcon() + 'Private by default — your data is yours alone</li>' +
      '      <li>' + okIcon() + 'Delayed market data · research & education, not advice</li>' +
      '    </ul>' +
      '    <div class="auth-cta"><button class="btn-auth inline" id="ctaSignup">Sign Up</button><button class="btn-auth inline btn-ghost" id="ctaLogin">Login</button></div>' +
      '    <p class="auth-disc">INVESTOR provides research and educational analysis only. It is not investment advice and does not execute trades for you. Market data is delayed.</p>' +
      '  </div>' +
      '  <div class="auth-card">' + authCardHTML() + '</div>' +
      '</div>';
    wireAuthUI();
  }
  function okIcon() { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>'; }

  function authCardHTML() {
    return '' +
      '<div class="auth-msg" id="authMsg"></div>' +
      // LOGIN
      '<div class="auth-pane active" data-pane="login">' +
      '  <h2>Welcome back</h2><p class="ac-sub">Log in to your INVESTOR account.</p>' +
      '  <div class="auth-field"><label>Email</label><div class="auth-input-wrap"><input class="auth-input" type="email" id="liEmail" autocomplete="email" placeholder="you@example.com"></div></div>' +
      '  <div class="auth-field"><label>Password</label>' + pwInput("liPw", "current-password") + '</div>' +
      '  <div class="auth-row"><label class="auth-check"><input type="checkbox" id="liRemember" checked>Remember me</label><button class="auth-link" data-go="forgot">Forgot password?</button></div>' +
      '  <button class="btn-auth" id="liBtn">Log in</button>' +
      '  <div class="auth-switch">New to INVESTOR? <button class="auth-link" data-go="signup">Create an account</button></div>' +
      '</div>' +
      // SIGNUP
      '<div class="auth-pane" data-pane="signup">' +
      '  <h2>Create your account</h2><p class="ac-sub">Start your private INVESTOR workspace.</p>' +
      '  <div class="auth-field"><label>Full name</label><div class="auth-input-wrap"><input class="auth-input" type="text" id="suName" autocomplete="name" placeholder="Your name"></div></div>' +
      '  <div class="auth-field"><label>Email</label><div class="auth-input-wrap"><input class="auth-input" type="email" id="suEmail" autocomplete="email" placeholder="you@example.com"></div></div>' +
      '  <div class="auth-field"><label>Password</label>' + pwInput("suPw", "new-password") + '<div class="pw-meter"><span id="suMeter"></span></div><div class="pw-hint" id="suHint">At least 8 characters.</div></div>' +
      '  <button class="btn-auth" id="suBtn">Create account</button>' +
      '  <div class="auth-switch">Already have an account? <button class="auth-link" data-go="login">Log in</button></div>' +
      '</div>' +
      // FORGOT
      '<div class="auth-pane" data-pane="forgot">' +
      '  <h2>Reset your password</h2><p class="ac-sub">We\'ll email you a secure reset link.</p>' +
      '  <div class="auth-field"><label>Email</label><div class="auth-input-wrap"><input class="auth-input" type="email" id="fgEmail" autocomplete="email" placeholder="you@example.com"></div></div>' +
      '  <button class="btn-auth" id="fgBtn">Send reset link</button>' +
      '  <div class="auth-switch"><button class="auth-link" data-go="login">Back to login</button></div>' +
      '</div>' +
      // VERIFY NOTICE
      '<div class="auth-pane" data-pane="verify">' +
      '  <h2>Check your email</h2><p class="ac-sub">We sent a verification link to <b id="vfEmail"></b>. Click it to activate your account, then log in.</p>' +
      '  <button class="btn-auth btn-ghost" id="vfResend">Resend link</button>' +
      '  <div class="auth-switch"><button class="auth-link" data-go="login">Back to login</button></div>' +
      '</div>' +
      // RESET (after clicking recovery link)
      '<div class="auth-pane" data-pane="reset">' +
      '  <h2>Set a new password</h2><p class="ac-sub">Choose a new password for your account.</p>' +
      '  <div class="auth-field"><label>New password</label>' + pwInput("rsPw", "new-password") + '<div class="pw-meter"><span id="rsMeter"></span></div></div>' +
      '  <button class="btn-auth" id="rsBtn">Update password</button>' +
      '</div>';
  }
  function pwInput(id, ac) {
    return '<div class="auth-input-wrap"><input class="auth-input pw" type="password" id="' + id + '" autocomplete="' + ac + '" placeholder="••••••••"><button type="button" class="pw-toggle" data-pw="' + id + '" aria-label="Show password">' + EYE + '</button></div>';
  }

  function showPane(name) {
    var panes = document.querySelectorAll("#authScreen .auth-pane");
    for (var i = 0; i < panes.length; i++) panes[i].classList.toggle("active", panes[i].getAttribute("data-pane") === name);
    clearMsg(el("authMsg"));
  }
  function pwScore(p) {
    var s = 0; if (p.length >= 8) s++; if (p.length >= 12) s++; if (/[a-z]/.test(p) && /[A-Z]/.test(p)) s++; if (/\d/.test(p)) s++; if (/[^A-Za-z0-9]/.test(p)) s++;
    return Math.min(s, 4);
  }
  function paintMeter(span, p) {
    if (!span) return;
    var sc = pwScore(p), cols = ["#f04444", "#f0a444", "#f0d444", "#9bd444", "#15b870"];
    span.style.width = (p ? (sc + 1) * 20 : 0) + "%";
    span.style.background = cols[sc];
  }

  // ── Wire welcome / auth events ───────────────────────────────────────────────
  function wireAuthUI() {
    el("ctaSignup").onclick = function () { showPane("signup"); el("suName").focus(); };
    el("ctaLogin").onclick = function () { showPane("login"); el("liEmail").focus(); };
    document.querySelectorAll("#authScreen [data-go]").forEach(function (b) { b.onclick = function () { showPane(b.getAttribute("data-go")); }; });
    document.querySelectorAll("#authScreen [data-pw]").forEach(function (b) { b.onclick = function () { togglePw(b); }; });
    var sm = el("suPw"); if (sm) sm.oninput = function () { paintMeter(el("suMeter"), sm.value); var h = el("suHint"); if (h) h.textContent = sm.value.length < 8 ? "At least 8 characters." : "Looks good."; };
    var rp = el("rsPw"); if (rp) rp.oninput = function () { paintMeter(el("rsMeter"), rp.value); };

    el("liBtn").onclick = doLogin;
    el("suBtn").onclick = doSignup;
    el("fgBtn").onclick = doForgot;
    el("rsBtn").onclick = doReset;
    el("vfResend").onclick = doResend;
    // Enter-to-submit
    bindEnter(["liEmail", "liPw"], doLogin);
    bindEnter(["suName", "suEmail", "suPw"], doSignup);
    bindEnter(["fgEmail"], doForgot);
    bindEnter(["rsPw"], doReset);
  }
  function bindEnter(ids, fn) { ids.forEach(function (id) { var e = el(id); if (e) e.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); fn(); } }); }); }
  function togglePw(btn) {
    var inp = el(btn.getAttribute("data-pw")); if (!inp) return;
    var show = inp.type === "password"; inp.type = show ? "text" : "password"; btn.innerHTML = show ? EYEOFF : EYE;
  }

  // ── Auth actions ─────────────────────────────────────────────────────────────
  var lastEmail = "";
  function doLogin() {
    var email = el("liEmail").value.trim(), pw = el("liPw").value, box = el("authMsg"), btn = el("liBtn");
    clearMsg(box);
    if (!email || !pw) return msg(box, "err", "Enter your email and password.");
    try { localStorage.setItem(RK, el("liRemember").checked ? "1" : "0"); } catch (e) {}
    busy(btn, true, "Logging in…");
    sb.auth.signInWithPassword({ email: email, password: pw }).then(function (r) {
      busy(btn, false);
      if (r.error) {
        if (/confirm/i.test(r.error.message)) { lastEmail = email; msg(box, "err", "Please verify your email first. <button class='auth-link' id='reSend'>Resend link</button>"); var rs = el("reSend"); if (rs) rs.onclick = function () { doResendTo(email); }; }
        else msg(box, "err", r.error.message);
      }
      // success → onAuthStateChange shows the app
    });
  }
  function doSignup() {
    var name = el("suName").value.trim(), email = el("suEmail").value.trim(), pw = el("suPw").value, box = el("authMsg"), btn = el("suBtn");
    clearMsg(box);
    if (!name) return msg(box, "err", "Please enter your name.");
    if (!email) return msg(box, "err", "Please enter your email.");
    if (pw.length < 8) return msg(box, "err", "Password must be at least 8 characters.");
    busy(btn, true, "Creating…");
    sb.auth.signUp({ email: email, password: pw, options: { data: { full_name: name }, emailRedirectTo: REDIRECT } }).then(function (r) {
      busy(btn, false);
      if (r.error) return msg(box, "err", r.error.message);
      lastEmail = email;
      el("vfEmail").textContent = email;
      showPane("verify");
    });
  }
  function doForgot() {
    var email = el("fgEmail").value.trim(), box = el("authMsg"), btn = el("fgBtn");
    clearMsg(box);
    if (!email) return msg(box, "err", "Enter your email.");
    busy(btn, true, "Sending…");
    sb.auth.resetPasswordForEmail(email, { redirectTo: REDIRECT }).then(function (r) {
      busy(btn, false);
      msg(box, "ok", "If an account exists for <b>" + esc(email) + "</b>, a reset link is on its way. Check your inbox.");
    });
  }
  function doReset() {
    var pw = el("rsPw").value, box = el("authMsg"), btn = el("rsBtn");
    clearMsg(box);
    if (pw.length < 8) return msg(box, "err", "Password must be at least 8 characters.");
    busy(btn, true, "Updating…");
    sb.auth.updateUser({ password: pw }).then(function (r) {
      busy(btn, false);
      if (r.error) return msg(box, "err", r.error.message);
      msg(box, "ok", "Password updated — you're now signed in.");
    });
  }
  function doResend() { doResendTo(lastEmail); }
  function doResendTo(email) {
    if (!email) return;
    sb.auth.resend({ type: "signup", email: email, options: { emailRedirectTo: REDIRECT } }).then(function (r) {
      var box = el("authMsg");
      if (r.error) msg(box, "err", r.error.message);
      else msg(box, "ok", "Verification link re-sent to <b>" + esc(email) + "</b>.");
    });
  }

  // ── Session handling + gate ──────────────────────────────────────────────────
  // currentUid tracks the logged-in identity so per-login side effects (profile
  // load, data layer boot) fire only on an actual change, not on every re-check.
  var currentUid = null;
  function handleSession(session, event) {
    var raw = session && session.user;
    var user = (raw && raw.email_confirmed_at) ? raw : null;
    window.investorUser = user;
    if (user) {
      document.body.classList.add("authed");
      if (currentUid !== user.id) {
        currentUid = user.id;
        paintUser(user);
        loadProfile(user);
        if (typeof window.onInvestorLogin === "function") { try { window.onInvestorLogin(user); } catch (e) {} }
      }
    } else {
      if (currentUid !== null) {
        currentUid = null;
        if (typeof window.onInvestorLogout === "function") { try { window.onInvestorLogout(); } catch (e) {} }
        closeAccount();
      }
      document.body.classList.remove("authed");
      if (raw && !raw.email_confirmed_at) { var v = el("vfEmail"); if (v) v.textContent = raw.email; showPane("verify"); }
    }
    document.body.classList.remove("auth-checking");
  }
  // Re-validate the session on refresh-restore (bfcache / back button) and when a
  // backgrounded tab becomes visible — covers logout-then-back, expired sessions
  // and cross-tab changes, so protected content can never linger after sign-out.
  function recheck() { sb.auth.getSession().then(function (r) { handleSession(r.data.session, "RECHECK"); }); }
  function paintUser(user) {
    var prof = window.investorProfile || {};
    var name = prof.full_name || (user.user_metadata && user.user_metadata.full_name) || "";
    var ini = initials(name, user.email);
    setText(".pf-n", name || user.email.split("@")[0]);
    setAvatar(".pf-av", ini, prof.avatar_url);
    setAvatar(".avatar", ini, prof.avatar_url);
  }
  function setText(sel, t) { var e = document.querySelector(sel); if (e) e.textContent = t; }
  function setAvatar(sel, ini, url) {
    var e = document.querySelector(sel); if (!e) return;
    if (url) { e.innerHTML = '<img src="' + esc(url) + '" alt="" style="width:100%;height:100%;object-fit:cover;border-radius:inherit">'; }
    else { e.textContent = ini; }
  }

  // ── Profile (profiles table) ─────────────────────────────────────────────────
  function loadProfile(user) {
    sb.from("profiles").select("full_name,avatar_url,notify").eq("id", user.id).maybeSingle().then(function (r) {
      if (r.error) { console.warn("profile load:", r.error.message); return; }
      window.investorProfile = r.data || {};
      paintUser(user);
    });
  }

  // ── Account / profile slide-over panel ───────────────────────────────────────
  function openAccount() {
    var user = window.investorUser; if (!user) return;
    var prof = window.investorProfile || {};
    var name = prof.full_name || (user.user_metadata && user.user_metadata.full_name) || "";
    var notify = prof.notify || { price_alerts: true, exit_alerts: true, product: false };
    var created = user.created_at ? new Date(user.created_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";
    var root = el("acctRoot");
    root.innerHTML =
      '<div class="acct-overlay" id="acctOv"></div>' +
      '<aside class="acct-panel" id="acctPanel">' +
      '  <div class="acct-head"><h3>Your account</h3><button class="acct-close" id="acctX">×</button></div>' +
      '  <div class="acct-body">' +
      '    <div class="acct-id">' +
      '      <label class="acct-av acct-av-edit" title="Change photo">' +
             (prof.avatar_url ? '<img src="' + esc(prof.avatar_url) + '" alt="" style="width:100%;height:100%;object-fit:cover">' : esc(initials(name, user.email))) +
      '        <span class="acct-av-cam"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg></span>' +
      '        <input type="file" id="avFile" accept="image/*" hidden></label>' +
      '      <div><div class="ai-name" id="acName">' + esc(name || "—") + '</div><div class="ai-mail">' + esc(user.email) + '</div><span class="ai-badge">✓ Verified</span></div>' +
      '    </div>' +
      '    <div class="acct-sec"><h4>Profile</h4>' +
      '      <div class="acct-field"><label>Full name</label><input class="auth-input" id="pfName" value="' + esc(name) + '"></div>' +
      '      <button class="btn-auth" id="pfSave">Save profile</button><div class="auth-msg" id="pfMsg"></div></div>' +
      '    <div class="acct-sec"><h4>Change password</h4>' +
      '      <div class="acct-field"><label>Current password</label>' + pwInput("cpOld", "current-password") + '</div>' +
      '      <div class="acct-field"><label>New password</label>' + pwInput("cpNew", "new-password") + '</div>' +
      '      <button class="btn-auth" id="cpSave">Update password</button><div class="auth-msg" id="cpMsg"></div></div>' +
      '    <div class="acct-sec"><h4>Notifications</h4>' +
      '      <label class="acct-toggle">Price alerts<input type="checkbox" id="nfPrice" ' + (notify.price_alerts ? "checked" : "") + '></label>' +
      '      <label class="acct-toggle">Exit / stop alerts<input type="checkbox" id="nfExit" ' + (notify.exit_alerts ? "checked" : "") + '></label>' +
      '      <label class="acct-toggle">Product updates<input type="checkbox" id="nfProd" ' + (notify.product ? "checked" : "") + '></label>' +
      '      <div class="auth-msg" id="nfMsg"></div></div>' +
      '    <div class="acct-sec"><h4>Session</h4>' +
      '      <div class="acct-note">Account created ' + created + '. You are signed in on this device' + (remembered() ? " and will stay signed in." : " for this browser session only.") + '</div>' +
      '      <div class="acct-row2" style="margin-top:12px"><button class="btn-auth btn-ghost" id="btnLogout">Log out</button><button class="btn-auth btn-ghost" id="btnLogoutAll">Log out everywhere</button></div></div>' +
      '    <div class="acct-sec"><h4>Your data</h4>' +
      '      <div class="acct-note">Download everything stored in your account as a JSON file.</div>' +
      '      <button class="btn-auth btn-ghost" id="btnExport" style="margin-top:10px">Export my data</button><div class="auth-msg" id="exMsg"></div></div>' +
      '    <div class="acct-sec acct-danger"><h4>Danger zone</h4>' +
      '      <div class="acct-note">Permanently delete your account and all of your data. This cannot be undone.</div>' +
      '      <button class="btn-auth btn-danger" id="btnDelete" style="margin-top:10px">Delete my account</button><div class="auth-msg" id="delMsg"></div></div>' +
      '  </div>' +
      '</aside>';
    requestAnimationFrame(function () { el("acctOv").classList.add("open"); el("acctPanel").classList.add("open"); });
    wireAccount(user);
  }
  function closeAccount() {
    var p = el("acctPanel"), o = el("acctOv");
    if (p) p.classList.remove("open"); if (o) o.classList.remove("open");
    setTimeout(function () { var r = el("acctRoot"); if (r) r.innerHTML = ""; }, 240);
  }
  function wireAccount(user) {
    el("acctX").onclick = closeAccount;
    el("acctOv").onclick = closeAccount;
    document.querySelectorAll("#acctRoot [data-pw]").forEach(function (b) { b.onclick = function () { togglePw(b); }; });

    el("pfSave").onclick = function () {
      var btn = el("pfSave"), box = el("pfMsg"), name = el("pfName").value.trim();
      busy(btn, true, "Saving…");
      Promise.all([
        sb.from("profiles").update({ full_name: name, updated_at: new Date().toISOString() }).eq("id", user.id),
        sb.auth.updateUser({ data: { full_name: name } })
      ]).then(function (res) {
        busy(btn, false);
        var e = res[0].error || res[1].error;
        if (e) return msg(box, "err", e.message);
        window.investorProfile = Object.assign(window.investorProfile || {}, { full_name: name });
        el("acName").textContent = name || "—";
        paintUser(user);
        msg(box, "ok", "Profile saved.");
      });
    };

    el("cpSave").onclick = function () {
      var btn = el("cpSave"), box = el("cpMsg"), oldp = el("cpOld").value, newp = el("cpNew").value;
      if (newp.length < 8) return msg(box, "err", "New password must be at least 8 characters.");
      busy(btn, true, "Updating…");
      // Re-authenticate with the current password before changing it.
      sb.auth.signInWithPassword({ email: user.email, password: oldp }).then(function (r) {
        if (r.error) { busy(btn, false); return msg(box, "err", "Current password is incorrect."); }
        return sb.auth.updateUser({ password: newp }).then(function (u) {
          busy(btn, false);
          if (u.error) return msg(box, "err", u.error.message);
          el("cpOld").value = ""; el("cpNew").value = "";
          msg(box, "ok", "Password updated.");
        });
      });
    };

    function saveNotify() {
      var notify = { price_alerts: el("nfPrice").checked, exit_alerts: el("nfExit").checked, product: el("nfProd").checked };
      sb.from("profiles").update({ notify: notify }).eq("id", user.id).then(function (r) {
        var box = el("nfMsg");
        if (r.error) return msg(box, "err", r.error.message);
        window.investorProfile = Object.assign(window.investorProfile || {}, { notify: notify });
        msg(box, "ok", "Preferences saved.");
      });
    }
    ["nfPrice", "nfExit", "nfProd"].forEach(function (id) { el(id).onchange = saveNotify; });

    el("avFile").onchange = function (ev) {
      var f = ev.target.files && ev.target.files[0]; if (!f) return;
      if (f.size > 3 * 1024 * 1024) { alert("Please choose an image under 3 MB."); return; }
      var ext = (f.name.split(".").pop() || "png").toLowerCase();
      var path = user.id + "/avatar." + ext;
      sb.storage.from("avatars").upload(path, f, { upsert: true, contentType: f.type }).then(function (r) {
        if (r.error) { alert("Upload failed: " + r.error.message); return; }
        var pub = sb.storage.from("avatars").getPublicUrl(path).data.publicUrl + "?t=" + Date.now();
        return sb.from("profiles").update({ avatar_url: pub }).eq("id", user.id).then(function () {
          window.investorProfile = Object.assign(window.investorProfile || {}, { avatar_url: pub });
          paintUser(user);
          var av = document.querySelector("#acctPanel .acct-av");
          if (av) av.innerHTML = '<img src="' + esc(pub) + '" alt="" style="width:100%;height:100%;object-fit:cover"><span class="acct-av-cam"></span><input type="file" id="avFile" accept="image/*" hidden>';
        });
      });
    };

    el("btnLogout").onclick = function () { sb.auth.signOut().then(function () { closeAccount(); }); };
    el("btnLogoutAll").onclick = function () { sb.auth.signOut({ scope: "global" }).then(function () { closeAccount(); }); };

    el("btnExport").onclick = function () {
      var btn = el("btnExport"), box = el("exMsg");
      busy(btn, true, "Gathering…");
      exportData(user).then(function (blob) {
        busy(btn, false);
        var a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "investor-data-" + new Date().toISOString().slice(0, 10) + ".json";
        a.click();
        msg(box, "ok", "Your data was downloaded.");
      }).catch(function (e) { busy(btn, false); msg(box, "err", "Export failed: " + e.message); });
    };

    el("btnDelete").onclick = function () {
      var box = el("delMsg");
      var sure = prompt('This permanently deletes your account and ALL your data. Type DELETE to confirm.');
      if (sure !== "DELETE") { msg(box, "info", "Deletion cancelled."); return; }
      var btn = el("btnDelete"); busy(btn, true, "Deleting…");
      sb.rpc("delete_own_account").then(function (r) {
        if (r.error) { busy(btn, false); return msg(box, "err", r.error.message); }
        sb.auth.signOut().then(function () { location.reload(); });
      });
    };
  }

  function exportData(user) {
    var tables = ["profiles", "holdings", "watchlist", "alerts", "journal", "reports", "strategy_profiles", "user_settings"];
    return Promise.all(tables.map(function (t) {
      return sb.from(t).select("*").then(function (r) { return [t, r.error ? { error: r.error.message } : r.data]; });
    })).then(function (pairs) {
      var out = { exported_at: new Date().toISOString(), account: { id: user.id, email: user.email }, data: {} };
      pairs.forEach(function (p) { out.data[p[0]] = p[1]; });
      return new Blob([JSON.stringify(out, null, 2)], { type: "application/json" });
    });
  }

  // ── Boot ─────────────────────────────────────────────────────────────────────
  function boot() {
    document.body.classList.add("auth-checking");
    injectAuthUI();
    // Wire the existing profile button + avatar to open the account panel.
    var pb = el("profileBtn"); if (pb) pb.onclick = function () { if (window.investorUser) openAccount(); };
    var av = document.querySelector(".topbar .avatar"); if (av) { av.style.cursor = "pointer"; av.title = "Your account"; av.onclick = function () { if (window.investorUser) openAccount(); }; }

    sb.auth.onAuthStateChange(function (event, session) {
      if (event === "PASSWORD_RECOVERY") { currentUid = null; document.body.classList.remove("authed", "auth-checking"); showPane("reset"); return; }
      handleSession(session, event);
    });
    sb.auth.getSession().then(function (r) { handleSession(r.data.session, "INIT"); });

    // Enforce the gate again after bfcache restore / tab refocus.
    window.addEventListener("pageshow", function (e) { if (e.persisted) recheck(); });
    document.addEventListener("visibilitychange", function () { if (!document.hidden) recheck(); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();

/* INVESTOR — Automated Trading module (Milestone 1 foundation).
 *
 * Self-contained front-end for the Automated Trading section. It is additive:
 * it does NOT modify app.js. It renders into #page-autotrade (9 sub-tabs),
 * persists all state in the browser (localStorage — same pattern as holdings /
 * watch / alerts), and talks only to the new /api/autotrade/* endpoints.
 *
 * Nothing here can place a real order. Paper trading evaluates strategies
 * on-demand against the real (delayed) candle feed; options are configured and
 * risk-checked but not paper-executed (no premium feed).
 */
(function () {
  "use strict";

  var LS = {
    strategies: "atStrategies",
    risk: "atRisk",
    active: "atActive",
    runs: "atRuns",
    history: "atHistory",
    brokers: "atBrokers",
    estop: "atEmergencyStop",
  };

  function load(key, dflt) {
    try { var s = localStorage.getItem(key); return s ? JSON.parse(s) : dflt; }
    catch (e) { return dflt; }
  }
  function save(key, val) { try { localStorage.setItem(key, JSON.stringify(val)); } catch (e) {} }
  function toast(msg, kind) { if (typeof window.showToast === "function") window.showToast(msg, kind || "ok"); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]; }); }
  function uid() { return "s" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }
  function inr(n) { if (n == null || isNaN(n)) return "—"; var v = Math.round(n * 100) / 100; return "₹" + v.toLocaleString("en-IN"); }
  function pnlClass(n) { return n > 0 ? "at-up" : n < 0 ? "at-dn" : ""; }
  function fmtT(t) {
    // Intraday bars carry epoch seconds (number); daily/weekly carry a date string.
    if (t == null) return "—";
    if (typeof t === "number") {
      try { return new Date(t * 1000).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }); }
      catch (e) { return String(t); }
    }
    return String(t);
  }

  var META = null;
  var state = {
    tab: "overview",
    strategies: load(LS.strategies, []),
    risk: load(LS.risk, null),
    active: load(LS.active, []),
    runs: load(LS.runs, {}),       // strategyId -> last result
    history: load(LS.history, []), // accumulated closed paper trades
    estop: load(LS.estop, false),
    editing: null,                 // strategy being edited in builder
    compare: [],                   // strategyIds selected to compare in paper tab
  };

  var DEFAULT_RISK = {
    capital: 10000, risk_per_trade_pct: 1.0, max_concurrent_risk: 200,
    max_daily_loss: 200, max_open_positions: 2, max_trades_per_day: 5,
    brokerage_pct: 0, slippage_pct: 0,
  };
  function risk() { return Object.assign({}, DEFAULT_RISK, state.risk || {}); }

  var FIELDS = [
    { g: "Price", opts: [["price.close", "Price (close)"], ["price.open", "Price (open)"], ["price.high", "Price (high)"], ["price.low", "Price (low)"]] },
    { g: "Bollinger", opts: [["bb.upper", "BB upper"], ["bb.mid", "BB middle"], ["bb.lower", "BB lower"], ["bb.pctb", "BB %B"]] },
    { g: "EMA", opts: [["ema.9", "EMA 9"], ["ema.21", "EMA 21"], ["ema.50", "EMA 50"]] },
    { g: "Momentum", opts: [["rsi", "RSI"], ["macd.line", "MACD line"], ["macd.signal", "MACD signal"], ["macd.hist", "MACD histogram"]] },
    { g: "Trend", opts: [["vwap", "VWAP"], ["supertrend.line", "Supertrend line"], ["supertrend.dir", "Supertrend direction (+1/-1)"], ["adx", "ADX"]] },
    { g: "Volume", opts: [["volume", "Volume"], ["volume.sma20", "Volume SMA(20)"]] },
  ];
  var OPS = [["gt", "is above"], ["lt", "is below"], ["gte", "is at/above"], ["lte", "is at/below"], ["cross_above", "crosses above"], ["cross_below", "crosses below"]];

  function fieldLabel(f) {
    for (var i = 0; i < FIELDS.length; i++) for (var j = 0; j < FIELDS[i].opts.length; j++) if (FIELDS[i].opts[j][0] === f) return FIELDS[i].opts[j][1];
    return f;
  }
  function fieldSelect(sel, cls) {
    var h = '<select class="' + cls + '">';
    FIELDS.forEach(function (grp) {
      h += '<optgroup label="' + esc(grp.g) + '">';
      grp.opts.forEach(function (o) { h += '<option value="' + o[0] + '"' + (o[0] === sel ? " selected" : "") + ">" + esc(o[1]) + "</option>"; });
      h += "</optgroup>";
    });
    return h + "</select>";
  }

  var TABS = [
    ["overview", "Overview"], ["builder", "Strategy Builder"], ["active", "Active Strategies"],
    ["paper", "Paper Trading"], ["positions", "Open Positions"], ["orders", "Orders"],
    ["history", "Trade History"], ["risk", "Risk Management"], ["brokers", "Broker Connections"],
  ];

  /* ---------------- bootstrap ---------------- */
  function ensureMeta() {
    if (META) return Promise.resolve(META);
    return fetch("/api/autotrade/meta").then(function (r) { return r.json(); }).then(function (j) { META = j || {}; return META; })
      .catch(function () { META = {}; return META; });
  }

  function mount() {
    var link = document.querySelector('.side-link[data-page="autotrade"]');
    if (link) link.addEventListener("click", function () { ensureMeta().then(render); });
    // If deep-loaded already active.
    var sec = document.getElementById("page-autotrade");
    if (sec && sec.classList.contains("active")) ensureMeta().then(render);
  }

  function setTab(t) { state.tab = t; render(); }

  function render() {
    var sec = document.getElementById("page-autotrade");
    if (!sec) return;
    var tabsHtml = TABS.map(function (t) {
      var badge = "";
      if (t[0] === "active") badge = ' <span class="at-count">' + state.active.length + "</span>";
      if (t[0] === "history") badge = ' <span class="at-count">' + state.history.length + "</span>";
      return '<button class="at-tab' + (state.tab === t[0] ? " active" : "") + '" data-attab="' + t[0] + '">' + esc(t[1]) + badge + "</button>";
    }).join("");
    sec.innerHTML =
      '<div class="pagehead"><div><h1>Automated Trading</h1>' +
      '<p class="sub">Build strategies, size them to your risk, and paper-trade them against the real (delayed) feed. ' +
      '<strong>No live orders</strong> — this is a research &amp; simulation foundation.</p></div></div>' +
      (state.estop ? '<div class="at-estop-banner">⛔ Emergency stop is ON — all strategies are paused. No paper or live actions run until you turn it off in Risk Management.</div>' : "") +
      '<div class="at-tabs">' + tabsHtml + "</div>" +
      '<div id="atBody" class="at-body"></div>';
    sec.querySelectorAll("[data-attab]").forEach(function (b) { b.addEventListener("click", function () { setTab(b.dataset.attab); }); });
    var body = sec.querySelector("#atBody");
    ({
      overview: renderOverview, builder: renderBuilder, active: renderActive,
      paper: renderPaper, positions: renderPositions, orders: renderOrders,
      history: renderHistory, risk: renderRisk, brokers: renderBrokers,
    }[state.tab] || renderOverview)(body);
  }

  /* ---------------- Overview ---------------- */
  function renderOverview(el) {
    var r = risk();
    var realised = 0, unreal = 0, open = 0;
    Object.keys(state.runs).forEach(function (id) {
      var run = state.runs[id];
      if (!run) return;
      realised += run.realised_pnl || 0;
      unreal += run.unrealised_pnl || 0;
      if (run.open_position) open += 1;
    });
    var cards = [
      ["Strategies", state.strategies.length, "saved"],
      ["Active", state.active.length, "running on-demand"],
      ["Open paper positions", open, "of max " + r.max_open_positions],
      ["Realised paper P&L", inr(realised), "", pnlClass(realised)],
      ["Unrealised paper P&L", inr(unreal), "", pnlClass(unreal)],
      ["Closed paper trades", state.history.length, "logged"],
    ];
    el.innerHTML =
      '<div class="at-stats">' + cards.map(function (c) {
        return '<div class="at-stat"><div class="at-stat-v ' + (c[3] || "") + '">' + esc(c[1]) + '</div><div class="at-stat-l">' + esc(c[0]) + '</div>' + (c[2] ? '<div class="at-stat-s">' + esc(c[2]) + "</div>" : "") + "</div>";
      }).join("") + "</div>" +
      '<div class="at-flowcard"><div class="at-sec-t">How the module is wired</div>' +
      '<div class="at-flow"><span>Market Data</span><i>→</i><span>Candle Builder</span><i>→</i><span class="on">Strategy Engine</span><i>→</i><span class="on">Risk Engine</span><i>→</i><span class="off">Order Manager</span><i>→</i><span class="off">Broker Adapter</span></div>' +
      '<p class="at-note">Green stages are live in this milestone. The <strong>Order Manager</strong> and <strong>Broker Adapter</strong> are built as a disabled, broker-independent interface for the next milestone — nothing places a real order.</p></div>' +
      '<div class="at-quick">' +
      '<button class="btn" data-go="builder">+ New strategy</button>' +
      '<button class="btn ghost" data-go="paper">Run paper trading</button>' +
      '<button class="btn ghost" data-go="risk">Risk settings</button>' +
      "</div>" +
      '<div class="at-disc">Research &amp; education only — not investment advice. Prices are ~15 min delayed. Planned risk limits are not guaranteed maximum losses.</div>';
    el.querySelectorAll("[data-go]").forEach(function (b) { b.addEventListener("click", function () { setTab(b.dataset.go); }); });
  }

  /* ---------------- Strategy Builder ---------------- */
  function blankStrategy() {
    return {
      id: uid(), name: "", instrument: { type: "equity", symbol: "" }, timeframe: "daily",
      indicators: { bollinger: { period: 20, stddev: 2 }, ema: { period: 21 }, rsi: { period: 14 }, macd: { fast: 12, slow: 26, signal: 9 }, supertrend: { period: 10, mult: 3 }, adx: { period: 14 }, volume: { period: 20 } },
      entry: { logic: "AND", conditions: [{ field: "price.close", op: "lte", field2: "bb.lower" }] },
      exit: { logic: "OR", conditions: [{ field: "price.close", op: "gte", field2: "bb.mid" }] },
      stop_loss: { type: "percent", value: 1 }, target: { type: "percent", value: 1.5 },
      trailing: { on: false, type: "percent", value: 0.5 },
      max_hold_bars: 24, session: { start: "09:15", end: "15:15" }, max_trades_per_day: 5,
    };
  }

  var DEF_IND = { bollinger: { period: 20, stddev: 2 }, ema: { period: 21 }, rsi: { period: 14 }, macd: { fast: 12, slow: 26, signal: 9 }, supertrend: { period: 10, mult: 3 }, adx: { period: 14 }, volume: { period: 20 } };
  function normIndicators(s) {
    s.indicators = s.indicators || {};
    Object.keys(DEF_IND).forEach(function (g) { s.indicators[g] = Object.assign({}, DEF_IND[g], s.indicators[g] || {}); });
    return s;
  }

  function renderBuilder(el) {
    var s = normIndicators(state.editing || blankStrategy());
    state.editing = s;
    var tfs = (META.timeframes || []);
    var tfOpts = tfs.map(function (t) {
      return '<option value="' + t.id + '"' + (t.id === s.timeframe ? " selected" : "") + (t.available ? "" : " disabled") + ">" + esc(t.label) + (t.available ? "" : " — unavailable") + "</option>";
    }).join("");
    var instOpts = (META.instruments || [{ id: "equity", label: "Equity" }]).map(function (i) {
      return '<option value="' + i.id + '"' + (i.id === s.instrument.type ? " selected" : "") + ">" + esc(i.label) + "</option>";
    }).join("");

    el.innerHTML =
      '<div class="at-two">' +
      '<div class="at-card">' +
      '<div class="at-sec-t">Strategy</div>' +
      '<label class="at-f"><span>Name</span><input id="atName" value="' + esc(s.name) + '" placeholder="My Bollinger reversion"></label>' +
      '<label class="at-f"><span>Instrument</span><select id="atInst">' + instOpts + "</select></label>" +
      '<label class="at-f"><span>Symbol</span><input id="atSym" value="' + esc(s.instrument.symbol || "") + '" placeholder="SBIN.NS"></label>' +
      '<div id="atOptWrap"></div>' +
      '<label class="at-f"><span>Timeframe</span><select id="atTf">' + tfOpts + "</select></label>" +
      '<div id="atTfNote" class="at-sub"></div>' +
      "</div>" +
      '<div class="at-card">' +
      '<div class="at-sec-t">Indicator parameters</div>' +
      '<div class="at-sub">Tune the indicators your conditions reference. Defaults shown.</div>' +
      indParamRows(s) +
      "</div>" +
      "</div>" +

      '<div class="at-card"><div class="at-sec-t">Entry conditions</div>' + condGroup("entry", s.entry) + "</div>" +
      '<div class="at-card"><div class="at-sec-t">Exit conditions</div>' + condGroup("exit", s.exit) + "</div>" +

      '<div class="at-two">' +
      '<div class="at-card"><div class="at-sec-t">Risk exits</div>' +
      riskExitRow("Stop-loss", "sl", s.stop_loss, [["percent", "% below entry"], ["atr", "× ATR"], ["price", "fixed price"]]) +
      riskExitRow("Target", "tgt", s.target, [["percent", "% above entry"], ["rr", "× risk (R:R)"], ["price", "fixed price"]]) +
      '<label class="at-f at-inline"><span>Trailing stop</span><input type="checkbox" id="atTrailOn"' + (s.trailing && s.trailing.on ? " checked" : "") + "></label>" +
      '<div class="at-row"><select id="atTrailType"><option value="percent"' + (s.trailing.type === "percent" ? " selected" : "") + '>% from peak</option><option value="atr"' + (s.trailing.type === "atr" ? " selected" : "") + '>× ATR</option></select><input id="atTrailVal" type="number" step="any" value="' + (s.trailing.value != null ? s.trailing.value : "") + '"></div>' +
      "</div>" +
      '<div class="at-card"><div class="at-sec-t">Session &amp; limits</div>' +
      '<label class="at-f"><span>Max holding (bars)</span><input id="atHold" type="number" min="0" value="' + (s.max_hold_bars || 0) + '"></label>' +
      '<div class="at-row"><label class="at-f"><span>Session start</span><input id="atSStart" value="' + esc(s.session.start || "") + '" placeholder="09:15"></label><label class="at-f"><span>Session end</span><input id="atSEnd" value="' + esc(s.session.end || "") + '" placeholder="15:15"></label></div>' +
      '<label class="at-f"><span>Max trades / day</span><input id="atMaxTd" type="number" min="0" value="' + (s.max_trades_per_day || 0) + '"></label>' +
      "</div>" +
      "</div>" +

      '<div class="at-builder-actions">' +
      '<select id="atTemplate" class="at-template"><option value="">Load a template…</option>' +
      (META.templates || []).map(function (t) { return '<option value="' + t.id + '">' + esc(t.name) + "</option>"; }).join("") +
      "</select>" +
      '<button class="btn" id="atSave">Save strategy</button>' +
      (state.editing && findStrategy(s.id) ? '<button class="btn ghost" id="atSaveRun">Save &amp; paper-trade</button>' : "") +
      '<button class="btn ghost" id="atCancel">Reset form</button>' +
      "</div>";

    wireBuilder(el, s);
  }

  function indParamRows(s) {
    var rows = [
      ["Bollinger", [["bollinger.period", "Period", s.indicators.bollinger.period], ["bollinger.stddev", "Std dev", s.indicators.bollinger.stddev]]],
      ["RSI", [["rsi.period", "Period", s.indicators.rsi.period]]],
      ["MACD", [["macd.fast", "Fast", s.indicators.macd.fast], ["macd.slow", "Slow", s.indicators.macd.slow], ["macd.signal", "Signal", s.indicators.macd.signal]]],
      ["Supertrend", [["supertrend.period", "Period", s.indicators.supertrend.period], ["supertrend.mult", "Mult", s.indicators.supertrend.mult]]],
      ["ADX", [["adx.period", "Period", s.indicators.adx.period]]],
      ["Volume", [["volume.period", "SMA period", s.indicators.volume.period]]],
    ];
    return rows.map(function (r) {
      return '<div class="at-ind-row"><span class="at-ind-n">' + esc(r[0]) + "</span>" + r[1].map(function (p) {
        return '<label class="at-mini"><span>' + esc(p[1]) + '</span><input data-ind="' + p[0] + '" type="number" step="any" value="' + (p[2] != null ? p[2] : "") + '"></label>';
      }).join("") + "</div>";
    }).join("");
  }

  function condGroup(which, grp) {
    grp = grp || { logic: "AND", conditions: [] };
    var h = '<div class="at-logic"><span>Match</span>' +
      '<select data-logic="' + which + '"><option value="AND"' + (grp.logic === "AND" ? " selected" : "") + '>ALL (AND)</option><option value="OR"' + (grp.logic === "OR" ? " selected" : "") + '>ANY (OR)</option></select><span>of the conditions below</span></div>';
    h += '<div class="at-conds" data-conds="' + which + '">';
    (grp.conditions || []).forEach(function (c, i) { h += condRow(which, c, i); });
    h += "</div>";
    h += '<button class="at-addcond" data-addcond="' + which + '">+ Add condition</button>';
    return h;
  }

  function condRow(which, c, i) {
    var useVal = !c.field2;
    return '<div class="at-cond" data-row="' + which + "-" + i + '">' +
      fieldSelect(c.field || "price.close", "at-cf") +
      '<select class="at-co">' + OPS.map(function (o) { return '<option value="' + o[0] + '"' + (o[0] === c.op ? " selected" : "") + ">" + esc(o[1]) + "</option>"; }).join("") + "</select>" +
      '<select class="at-cmode"><option value="field"' + (!useVal ? " selected" : "") + '>indicator</option><option value="value"' + (useVal ? " selected" : "") + '>value</option></select>' +
      '<span class="at-crhs">' + (useVal
        ? '<input class="at-cval" type="number" step="any" value="' + (c.value != null ? c.value : "") + '">'
        : fieldSelect(c.field2 || "bb.mid", "at-cf2")) + "</span>" +
      '<button class="at-delcond" title="Remove">✕</button>' +
      "</div>";
  }

  function riskExitRow(label, key, cfg, types) {
    cfg = cfg || { type: types[0][0], value: "" };
    return '<label class="at-f"><span>' + esc(label) + "</span></label>" +
      '<div class="at-row"><select data-rx="' + key + 'Type">' + types.map(function (t) { return '<option value="' + t[0] + '"' + (t[0] === cfg.type ? " selected" : "") + ">" + esc(t[1]) + "</option>"; }).join("") +
      '</select><input data-rx="' + key + 'Val" type="number" step="any" value="' + (cfg.value != null ? cfg.value : "") + '"></div>';
  }

  function wireBuilder(el, s) {
    function syncOpt() {
      var t = el.querySelector("#atInst").value;
      var wrap = el.querySelector("#atOptWrap");
      if (t === "equity") { wrap.innerHTML = ""; return; }
      var o = (s.instrument.option || {});
      wrap.innerHTML = '<div class="at-optbox"><div class="at-sub">Options are configured &amp; risk-checked (lot size), but not paper-executed — no option premium feed. ' +
        'Enter lot size (and an optional premium) so the Risk engine can size or reject.</div>' +
        '<div class="at-row"><label class="at-f"><span>Lot size</span><input id="atLot" type="number" min="0" value="' + (o.lot_size != null ? o.lot_size : "") + '"></label>' +
        '<label class="at-f"><span>Premium (optional)</span><input id="atPrem" type="number" step="any" value="' + (o.premium != null ? o.premium : "") + '"></label></div></div>';
    }
    function syncTfNote() {
      var id = el.querySelector("#atTf").value;
      var tf = (META.timeframes || []).find(function (t) { return t.id === id; });
      el.querySelector("#atTfNote").textContent = tf ? (tf.note || "") : "";
    }
    el.querySelector("#atInst").addEventListener("change", syncOpt);
    el.querySelector("#atTf").addEventListener("change", syncTfNote);
    syncOpt(); syncTfNote();

    // condition add/remove/mode
    el.querySelectorAll("[data-addcond]").forEach(function (b) {
      b.addEventListener("click", function () {
        collect(el, s); // persist current form into s first
        var w = b.dataset.addcond;
        s[w].conditions.push({ field: "price.close", op: "gt", value: 0 });
        renderBuilder(el);
      });
    });
    el.querySelectorAll(".at-delcond").forEach(function (b) {
      b.addEventListener("click", function () {
        collect(el, s);
        var row = b.closest(".at-cond"); var parent = b.closest("[data-conds]");
        var which = parent.dataset.conds; var idx = Array.prototype.indexOf.call(parent.children, row);
        s[which].conditions.splice(idx, 1); renderBuilder(el);
      });
    });
    el.querySelectorAll(".at-cmode").forEach(function (sel) {
      sel.addEventListener("change", function () {
        var rhs = sel.parentElement.querySelector(".at-crhs");
        rhs.innerHTML = sel.value === "value" ? '<input class="at-cval" type="number" step="any" value="0">' : fieldSelect("bb.mid", "at-cf2");
      });
    });

    el.querySelector("#atTemplate").addEventListener("change", function () {
      var id = this.value; if (!id) return;
      var tpl = (META.templates || []).find(function (t) { return t.id === id; });
      if (!tpl) return;
      var ns = JSON.parse(JSON.stringify(tpl)); ns.id = s.id; state.editing = ns; renderBuilder(el);
      toast("Template loaded — tune and save", "ok");
    });
    el.querySelector("#atCancel").addEventListener("click", function () { state.editing = null; renderBuilder(el); });
    el.querySelector("#atSave").addEventListener("click", function () { if (saveStrategy(el, s)) { setTab("active"); } });
    var sr = el.querySelector("#atSaveRun");
    if (sr) sr.addEventListener("click", function () { if (saveStrategy(el, s)) { state.paperSel = s.id; setTab("paper"); runPaper(s.id); } });
  }

  function collect(el, s) {
    s.name = el.querySelector("#atName").value.trim();
    s.instrument.type = el.querySelector("#atInst").value;
    s.instrument.symbol = el.querySelector("#atSym").value.trim().toUpperCase();
    if (s.instrument.type !== "equity") {
      var lot = el.querySelector("#atLot"), prem = el.querySelector("#atPrem");
      s.instrument.lot_size = lot && lot.value ? +lot.value : null;
      s.instrument.option = { lot_size: s.instrument.lot_size, premium: prem && prem.value ? +prem.value : null };
      s.instrument.premium = s.instrument.option.premium;
    } else { delete s.instrument.option; delete s.instrument.lot_size; delete s.instrument.premium; }
    s.timeframe = el.querySelector("#atTf").value;
    el.querySelectorAll("[data-ind]").forEach(function (inp) {
      var path = inp.dataset.ind.split("."); var grp = path[0], key = path[1];
      s.indicators[grp] = s.indicators[grp] || {}; if (inp.value !== "") s.indicators[grp][key] = +inp.value;
    });
    ["entry", "exit"].forEach(function (which) {
      var logicSel = el.querySelector('[data-logic="' + which + '"]');
      s[which] = { logic: logicSel ? logicSel.value : "AND", conditions: [] };
      var cont = el.querySelector('[data-conds="' + which + '"]');
      if (!cont) return;
      cont.querySelectorAll(".at-cond").forEach(function (row) {
        var cond = { field: row.querySelector(".at-cf").value, op: row.querySelector(".at-co").value };
        var mode = row.querySelector(".at-cmode").value;
        if (mode === "value") { var v = row.querySelector(".at-cval"); cond.value = v && v.value !== "" ? +v.value : 0; }
        else { var f2 = row.querySelector(".at-cf2"); cond.field2 = f2 ? f2.value : "bb.mid"; }
        s[which].conditions.push(cond);
      });
    });
    s.stop_loss = { type: el.querySelector('[data-rx="slType"]').value, value: num(el.querySelector('[data-rx="slVal"]')) };
    s.target = { type: el.querySelector('[data-rx="tgtType"]').value, value: num(el.querySelector('[data-rx="tgtVal"]')) };
    s.trailing = { on: el.querySelector("#atTrailOn").checked, type: el.querySelector("#atTrailType").value, value: num(el.querySelector("#atTrailVal")) };
    s.max_hold_bars = +el.querySelector("#atHold").value || 0;
    s.session = { start: el.querySelector("#atSStart").value.trim(), end: el.querySelector("#atSEnd").value.trim() };
    s.max_trades_per_day = +el.querySelector("#atMaxTd").value || 0;
  }
  function num(inp) { return inp && inp.value !== "" ? +inp.value : null; }

  function saveStrategy(el, s) {
    collect(el, s);
    if (!s.name) { toast("Give the strategy a name", "warn"); return false; }
    if (s.instrument.type === "equity" && !s.instrument.symbol) { toast("Enter a symbol (e.g. SBIN.NS)", "warn"); return false; }
    if (!s.entry.conditions.length) { toast("Add at least one entry condition", "warn"); return false; }
    var idx = state.strategies.findIndex(function (x) { return x.id === s.id; });
    if (idx >= 0) state.strategies[idx] = s; else state.strategies.push(s);
    save(LS.strategies, state.strategies);
    state.editing = null;
    toast("Strategy saved", "ok");
    return true;
  }
  function findStrategy(id) { return state.strategies.find(function (s) { return s.id === id; }); }

  /* ---------------- Active Strategies ---------------- */
  function renderActive(el) {
    if (!state.strategies.length) { el.innerHTML = empty("No strategies yet.", "Create one in the Strategy Builder.", "builder", "+ New strategy"); wireEmpty(el); return; }
    el.innerHTML = '<div class="at-list">' + state.strategies.map(function (s) {
      var on = state.active.indexOf(s.id) >= 0;
      var run = state.runs[s.id];
      var tf = (META.timeframes || []).find(function (t) { return t.id === s.timeframe; });
      return '<div class="at-srow">' +
        '<div class="at-srow-main"><div class="at-srow-t">' + esc(s.name) + ' <span class="at-tag">' + esc((s.instrument.type || "equity").replace("_", " ")) + "</span>" + (on ? ' <span class="at-tag on">active</span>' : "") + "</div>" +
        '<div class="at-srow-s">' + esc(s.instrument.symbol || "—") + " · " + esc(tf ? tf.label : s.timeframe) + " · " + (s.entry.conditions.length) + " entry / " + (s.exit.conditions.length) + " exit rules" +
        (run ? " · last paper P&L " + inr((run.realised_pnl || 0) + (run.unrealised_pnl || 0)) : "") + "</div></div>" +
        '<div class="at-srow-act">' +
        '<button class="btn sm" data-run="' + s.id + '">Paper-trade</button>' +
        '<button class="btn ghost sm" data-toggle="' + s.id + '">' + (on ? "Deactivate" : "Activate") + "</button>" +
        '<button class="btn ghost sm" data-edit="' + s.id + '">Edit</button>' +
        '<button class="btn ghost sm" data-del="' + s.id + '">Delete</button>' +
        "</div></div>";
    }).join("") + "</div>";
    el.querySelectorAll("[data-run]").forEach(function (b) { b.addEventListener("click", function () { state.paperSel = b.dataset.run; setTab("paper"); runPaper(b.dataset.run); }); });
    el.querySelectorAll("[data-toggle]").forEach(function (b) { b.addEventListener("click", function () { toggleActive(b.dataset.toggle); render(); }); });
    el.querySelectorAll("[data-edit]").forEach(function (b) { b.addEventListener("click", function () { state.editing = JSON.parse(JSON.stringify(findStrategy(b.dataset.edit))); setTab("builder"); }); });
    el.querySelectorAll("[data-del]").forEach(function (b) { b.addEventListener("click", function () { if (confirm("Delete this strategy? This cannot be undone.")) { delStrategy(b.dataset.del); render(); } }); });
  }
  function toggleActive(id) {
    var i = state.active.indexOf(id);
    if (i >= 0) state.active.splice(i, 1); else {
      if (state.active.length >= risk().max_open_positions) { /* allow activation; open-position cap enforced at entry */ }
      state.active.push(id);
    }
    save(LS.active, state.active);
  }
  function delStrategy(id) {
    state.strategies = state.strategies.filter(function (s) { return s.id !== id; });
    state.active = state.active.filter(function (x) { return x !== id; });
    delete state.runs[id];
    save(LS.strategies, state.strategies); save(LS.active, state.active); save(LS.runs, state.runs);
    toast("Strategy deleted", "ok");
  }

  /* ---------------- Paper Trading ---------------- */
  function renderPaper(el) {
    if (!state.strategies.length) { el.innerHTML = empty("No strategies to paper-trade.", "Build one first.", "builder", "+ New strategy"); wireEmpty(el); return; }
    var sel = state.paperSel || state.strategies[0].id;
    state.paperSel = sel;
    el.innerHTML =
      '<div class="at-paperbar">' +
      '<select id="atPaperSel">' + state.strategies.map(function (s) { return '<option value="' + s.id + '"' + (s.id === sel ? " selected" : "") + ">" + esc(s.name) + " (" + esc(s.instrument.symbol || s.instrument.type) + ")</option>"; }).join("") + "</select>" +
      '<button class="btn" id="atRunBtn">▶ Run paper trading</button>' +
      '<span class="at-sub">Evaluates the strategy on the latest available candles (delayed feed).</span>' +
      "</div>" +
      '<div id="atRunOut"></div>' +
      '<div class="at-sec-t" style="margin-top:18px">Compare strategies</div>' +
      '<div class="at-sub">Each strategy is simulated independently on its own symbol &amp; timeframe.</div>' +
      '<div id="atCompare" class="at-cmp"></div>';
    el.querySelector("#atPaperSel").addEventListener("change", function () { state.paperSel = this.value; renderRunOut(el); });
    el.querySelector("#atRunBtn").addEventListener("click", function () { runPaper(sel); });
    renderRunOut(el);
    renderCompare(el.querySelector("#atCompare"));
  }

  function runPaper(id) {
    if (state.estop) { toast("Emergency stop is ON — turn it off in Risk Management", "warn"); render(); return; }
    var s = findStrategy(id); if (!s) return;
    var out = document.getElementById("atRunOut");
    if (out) out.innerHTML = '<div class="at-card"><span class="spinner"></span> Running paper simulation for ' + esc(s.name) + "…</div>";
    fetch("/api/autotrade/backtest", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ strategy: s, risk: risk(), costs: { brokerage_pct: risk().brokerage_pct, slippage_pct: risk().slippage_pct } }),
    }).then(function (r) { return r.json(); }).then(function (res) {
      state.runs[id] = res; save(LS.runs, state.runs);
      // Merge closed trades into history (dedup by strategy+entry_time+exit_time).
      mergeHistory(s, res);
      var el = document.getElementById("page-autotrade");
      if (state.tab === "paper") renderRunOut(el); else render();
      if (res.data_status === "ok") toast("Paper run complete — " + (res.trades ? res.trades.length : 0) + " trades", "ok");
      else toast(res.data_note || "Data unavailable", "warn");
    }).catch(function (e) {
      if (out) out.innerHTML = '<div class="at-card at-err">Could not run: ' + esc(e.message || e) + "</div>";
    });
  }

  function mergeHistory(s, res) {
    if (!res || !res.trades || !res.trades.length) return;
    var seen = {};
    state.history.forEach(function (t) { seen[t._k] = true; });
    res.trades.forEach(function (t) {
      var k = s.id + "|" + t.entry_time + "|" + t.exit_time + "|" + t.entry;
      if (!seen[k]) { state.history.push(Object.assign({ _k: k, strategy: s.name, strategy_id: s.id, symbol: res.symbol || s.instrument.symbol }, t)); seen[k] = true; }
    });
    // Keep history bounded.
    if (state.history.length > 500) state.history = state.history.slice(-500);
    save(LS.history, state.history);
  }

  function renderRunOut(el) {
    var out = el.querySelector ? el.querySelector("#atRunOut") : document.getElementById("atRunOut");
    if (!out) return;
    var res = state.runs[state.paperSel];
    var s = findStrategy(state.paperSel);
    if (!res) { out.innerHTML = '<div class="at-card at-muted">Not run yet. Click “Run paper trading”.</div>'; return; }
    if (res.data_status !== "ok") {
      out.innerHTML = '<div class="at-card at-warn"><div class="at-sec-t">⚠ Data unavailable</div><p>' + esc(res.data_note || "This strategy could not be evaluated.") + "</p>" +
        (s && s.instrument.type !== "equity" ? "<p class='at-sub'>Options are sized &amp; risk-checked but not paper-executed in this milestone.</p>" : "") + "</div>";
      return;
    }
    var st = res.stats || {};
    var tiles = [
      ["Trades", st.trades || 0], ["Win rate", st.win_rate != null ? st.win_rate + "%" : "—"],
      ["Realised P&L", inr(res.realised_pnl), pnlClass(res.realised_pnl)],
      ["Unrealised", inr(res.unrealised_pnl), pnlClass(res.unrealised_pnl)],
      ["Profit factor", st.profit_factor != null && isFinite(st.profit_factor) ? st.profit_factor : (st.wins ? "∞" : "—")],
      ["Max drawdown", inr(st.max_drawdown), "at-dn"],
    ];
    var h = '<div class="at-card"><div class="at-sec-t">' + esc(s ? s.name : "") + ' — paper result <span class="at-sub">' + esc(res.symbol) + " · " + esc(res.timeframe) + " · " + (res.candles_fetched || 0) + " candles</span></div>" +
      '<div class="at-tiles">' + tiles.map(function (t) { return '<div class="at-tile"><div class="at-tile-v ' + (t[2] || "") + '">' + esc(t[1]) + '</div><div class="at-tile-l">' + esc(t[0]) + "</div></div>"; }).join("") + "</div>";
    if (res.open_position) {
      var p = res.open_position;
      h += '<div class="at-open">Open: ' + p.qty + " @ " + inr(p.entry) + " · now " + inr(p.last) + ' <span class="' + pnlClass(p.unrealised_pnl) + '">' + inr(p.unrealised_pnl) + " (" + p.unrealised_pct + "%)</span> · stop " + (p.stop ? inr(p.stop) : "—") + "</div>";
    }
    h += tradeTable(res.trades || []);
    if (res.rejections && res.rejections.length) {
      h += '<details class="at-rej"><summary>' + res.rejections.length + ' signals rejected (why)</summary><ul>' +
        res.rejections.slice(-20).map(function (r) { return "<li>" + esc(r.time) + " @ " + inr(r.price) + " — " + esc(r.reason) + "</li>"; }).join("") + "</ul></details>";
    }
    h += "</div>";
    out.innerHTML = h;
  }

  function tradeTable(trades) {
    if (!trades.length) return '<div class="at-muted">No trades generated on the available data. (This is an honest result — the conditions never triggered a complete round-trip.)</div>';
    return '<div class="at-tblwrap"><table class="at-tbl"><thead><tr><th>Entry</th><th>Exit</th><th>Qty</th><th>P&L</th><th>%</th><th>Reason</th></tr></thead><tbody>' +
      trades.slice(-40).reverse().map(function (t) {
        return "<tr><td>" + esc(fmtT(t.entry_time)) + "<br><span class='at-sub'>" + inr(t.entry) + "</span></td>" +
          "<td>" + esc(fmtT(t.exit_time)) + "<br><span class='at-sub'>" + inr(t.exit) + "</span></td>" +
          "<td>" + t.qty + "</td><td class='" + pnlClass(t.pnl) + "'>" + inr(t.pnl) + "</td><td class='" + pnlClass(t.pnl) + "'>" + t.pnl_pct + "%</td>" +
          "<td class='at-sub'>" + esc(t.exit_reason) + "</td></tr>";
      }).join("") + "</tbody></table></div>";
  }

  function renderCompare(el) {
    if (!el) return;
    var rows = state.strategies.filter(function (s) { return state.runs[s.id]; });
    if (!rows.length) { el.innerHTML = '<div class="at-muted">Run two or more strategies to compare them here.</div>'; return; }
    el.innerHTML = '<div class="at-tblwrap"><table class="at-tbl"><thead><tr><th>Strategy</th><th>Symbol</th><th>Trades</th><th>Win%</th><th>Realised</th><th>PF</th></tr></thead><tbody>' +
      rows.map(function (s) {
        var r = state.runs[s.id], st = r.stats || {};
        if (r.data_status !== "ok") return "<tr><td>" + esc(s.name) + "</td><td colspan='5' class='at-sub'>" + esc(r.data_note || "data unavailable") + "</td></tr>";
        return "<tr><td>" + esc(s.name) + "</td><td>" + esc(r.symbol) + "</td><td>" + (st.trades || 0) + "</td><td>" + (st.win_rate != null ? st.win_rate + "%" : "—") + "</td>" +
          "<td class='" + pnlClass(r.realised_pnl) + "'>" + inr(r.realised_pnl) + "</td><td>" + (st.profit_factor != null && isFinite(st.profit_factor) ? st.profit_factor : "—") + "</td></tr>";
      }).join("") + "</tbody></table></div>";
  }

  /* ---------------- Open Positions ---------------- */
  function renderPositions(el) {
    var positions = [];
    state.strategies.forEach(function (s) {
      var r = state.runs[s.id];
      if (r && r.open_position) positions.push(Object.assign({ strategy: s.name }, r.open_position));
    });
    var r = risk();
    var exposure = positions.reduce(function (a, p) { return a + p.qty * p.last; }, 0);
    if (!positions.length) { el.innerHTML = '<div class="at-card at-muted">No open paper positions. Positions appear here after a paper run leaves a trade open at the last candle.</div>'; return; }
    el.innerHTML = '<div class="at-card"><div class="at-sec-t">Open paper positions <span class="at-sub">' + positions.length + " of max " + r.max_open_positions + " · exposure " + inr(exposure) + "</span></div>" +
      '<div class="at-tblwrap"><table class="at-tbl"><thead><tr><th>Strategy</th><th>Symbol</th><th>Qty</th><th>Entry</th><th>Now</th><th>Stop</th><th>Target</th><th>Unrealised</th></tr></thead><tbody>' +
      positions.map(function (p) {
        return "<tr><td>" + esc(p.strategy) + "</td><td>" + esc(p.symbol) + "</td><td>" + p.qty + "</td><td>" + inr(p.entry) + "</td><td>" + inr(p.last) + "</td><td>" + (p.stop ? inr(p.stop) : "—") + "</td><td>" + (p.target ? inr(p.target) : "—") + "</td>" +
          "<td class='" + pnlClass(p.unrealised_pnl) + "'>" + inr(p.unrealised_pnl) + " (" + p.unrealised_pct + "%)</td></tr>";
      }).join("") + "</tbody></table></div></div>";
  }

  /* ---------------- Orders ---------------- */
  function renderOrders(el) {
    // Paper "orders" are the simulated fills derived from trades + open entries.
    var orders = [];
    state.strategies.forEach(function (s) {
      var r = state.runs[s.id]; if (!r) return;
      (r.trades || []).forEach(function (t) {
        orders.push({ strategy: s.name, symbol: r.symbol, side: "BUY", qty: t.qty, price: t.entry, time: t.entry_time, status: "FILLED (paper)" });
        orders.push({ strategy: s.name, symbol: r.symbol, side: "SELL", qty: t.qty, price: t.exit, time: t.exit_time, status: "FILLED (paper)" });
      });
      if (r.open_position) orders.push({ strategy: s.name, symbol: r.symbol, side: "BUY", qty: r.open_position.qty, price: r.open_position.entry, time: r.open_position.entry_time, status: "OPEN (paper)" });
    });
    orders.sort(function (a, b) { return String(b.time).localeCompare(String(a.time)); });
    el.innerHTML = '<div class="at-ordbanner">Live order placement is <strong>disabled</strong> in this milestone. These are <strong>paper (simulated)</strong> orders only — the broker-independent Order Manager is built but not activated.</div>' +
      (orders.length ? '<div class="at-tblwrap"><table class="at-tbl"><thead><tr><th>Time</th><th>Strategy</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Price</th><th>Status</th></tr></thead><tbody>' +
        orders.slice(0, 100).map(function (o) {
          return "<tr><td>" + esc(fmtT(o.time)) + "</td><td>" + esc(o.strategy) + "</td><td>" + esc(o.symbol) + "</td><td class='" + (o.side === "BUY" ? "at-up" : "at-dn") + "'>" + o.side + "</td><td>" + o.qty + "</td><td>" + inr(o.price) + "</td><td class='at-sub'>" + esc(o.status) + "</td></tr>";
        }).join("") + "</tbody></table></div>"
        : '<div class="at-card at-muted">No paper orders yet. Run a strategy in Paper Trading.</div>');
  }

  /* ---------------- Trade History ---------------- */
  function renderHistory(el) {
    if (!state.history.length) { el.innerHTML = '<div class="at-card at-muted">No closed paper trades yet.</div>'; return; }
    var hist = state.history.slice().reverse();
    var total = hist.reduce(function (a, t) { return a + (t.pnl || 0); }, 0);
    var wins = hist.filter(function (t) { return t.pnl > 0; }).length;
    el.innerHTML = '<div class="at-card"><div class="at-sec-t">Closed paper trades <span class="at-sub">' + hist.length + " trades · " + wins + " wins · net " + inr(total) + "</span>" +
      ' <button class="btn ghost sm" id="atHistCsv">↓ CSV</button> <button class="btn ghost sm" id="atHistClear">Clear</button></div>' +
      '<div class="at-tblwrap"><table class="at-tbl"><thead><tr><th>Strategy</th><th>Symbol</th><th>Entry</th><th>Exit</th><th>Qty</th><th>P&L</th><th>Reason</th></tr></thead><tbody>' +
      hist.slice(0, 200).map(function (t) {
        return "<tr><td>" + esc(t.strategy) + "</td><td>" + esc(t.symbol) + "</td><td>" + esc(fmtT(t.entry_time)) + "<br><span class='at-sub'>" + inr(t.entry) + "</span></td><td>" + esc(fmtT(t.exit_time)) + "<br><span class='at-sub'>" + inr(t.exit) + "</span></td><td>" + t.qty + "</td><td class='" + pnlClass(t.pnl) + "'>" + inr(t.pnl) + " (" + t.pnl_pct + "%)</td><td class='at-sub'>" + esc(t.exit_reason) + "</td></tr>";
      }).join("") + "</tbody></table></div></div>";
    el.querySelector("#atHistClear").addEventListener("click", function () { if (confirm("Clear paper trade history? This cannot be undone.")) { state.history = []; save(LS.history, state.history); render(); } });
    el.querySelector("#atHistCsv").addEventListener("click", function () { exportCsv(hist); });
  }
  function exportCsv(hist) {
    var head = ["strategy", "symbol", "entry_time", "entry", "exit_time", "exit", "qty", "pnl", "pnl_pct", "exit_reason"];
    var rows = hist.map(function (t) { return head.map(function (k) { return '"' + String(t[k] == null ? "" : t[k]).replace(/"/g, '""') + '"'; }).join(","); });
    var blob = new Blob([head.join(",") + "\n" + rows.join("\n")], { type: "text/csv" });
    var a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "paper_trades.csv"; a.click();
  }

  /* ---------------- Risk Management ---------------- */
  function renderRisk(el) {
    var r = risk();
    // Live exposure/P&L from current runs.
    var realised = 0, unreal = 0, openRisk = 0, openCount = 0;
    state.strategies.forEach(function (s) {
      var run = state.runs[s.id]; if (!run) return;
      realised += run.realised_pnl || 0; unreal += run.unrealised_pnl || 0;
      if (run.open_position) { openCount += 1; var p = run.open_position; if (p.stop) openRisk += Math.abs(p.entry - p.stop) * p.qty; }
    });
    var dayPnl = realised + unreal;
    var fields = [
      ["capital", "Initial capital (₹)"], ["risk_per_trade_pct", "Max risk per trade (%)"],
      ["max_concurrent_risk", "Max concurrent risk (₹)"], ["max_daily_loss", "Max daily loss (₹)"],
      ["max_open_positions", "Max open positions"], ["max_trades_per_day", "Max trades / day"],
      ["brokerage_pct", "Brokerage (%)"], ["slippage_pct", "Est. slippage (%)"],
    ];
    el.innerHTML =
      '<div class="at-two">' +
      '<div class="at-card"><div class="at-sec-t">Planned risk limits</div>' +
      '<div class="at-sub">Per-trade size is computed from the stop distance and this budget. These are <strong>planned</strong> limits, not guaranteed maximum losses.</div>' +
      '<div class="at-riskgrid">' + fields.map(function (f) {
        return '<label class="at-mini"><span>' + esc(f[1]) + '</span><input data-risk="' + f[0] + '" type="number" step="any" value="' + (r[f[0]] != null ? r[f[0]] : "") + '"></label>';
      }).join("") + "</div>" +
      '<button class="btn" id="atRiskSave" style="margin-top:12px">Save limits</button> <button class="btn ghost" id="atRiskReset">Reset to defaults</button>' +
      "</div>" +
      '<div class="at-card"><div class="at-sec-t">Live risk usage</div>' +
      '<div class="at-tiles">' +
      tile("Per-trade budget", inr(r.capital * r.risk_per_trade_pct / 100)) +
      tile("Open positions", openCount + " / " + r.max_open_positions) +
      tile("Open risk", inr(openRisk), openRisk > r.max_concurrent_risk ? "at-dn" : "") +
      tile("Day P&L (paper)", inr(dayPnl), pnlClass(dayPnl)) +
      tile("Realised", inr(realised), pnlClass(realised)) +
      tile("Max drawdown*", inr(Math.min.apply(null, [0].concat(state.strategies.map(function (s) { return (state.runs[s.id] && state.runs[s.id].stats || {}).max_drawdown || 0; })))), "at-dn") +
      "</div>" +
      (openRisk > r.max_concurrent_risk ? '<div class="at-warn-line">⚠ Open risk exceeds the concurrent-risk limit.</div>' : "") +
      (dayPnl <= -r.max_daily_loss ? '<div class="at-warn-line">⚠ Day P&L has breached the max daily loss — new entries should be halted.</div>' : "") +
      '<p class="at-sub">*Max drawdown is per-strategy from the last paper run. Duplicate-order prevention is enforced in the engine (one open position per strategy; a signal fires only when flat).</p>' +
      "</div>" +
      "</div>" +
      '<div class="at-card"><div class="at-sec-t">Emergency stop</div>' +
      '<div class="at-sub">Immediately pause every strategy. While ON, no paper run (or future live action) executes.</div>' +
      '<button class="btn ' + (state.estop ? "" : "danger") + '" id="atEstop">' + (state.estop ? "Resume trading" : "⛔ Activate emergency stop") + "</button></div>";
    el.querySelector("#atRiskSave").addEventListener("click", function () {
      var nr = {}; el.querySelectorAll("[data-risk]").forEach(function (i) { if (i.value !== "") nr[i.dataset.risk] = +i.value; });
      state.risk = nr; save(LS.risk, nr); toast("Risk limits saved", "ok"); render();
    });
    el.querySelector("#atRiskReset").addEventListener("click", function () { state.risk = null; save(LS.risk, null); toast("Reset to defaults", "ok"); render(); });
    el.querySelector("#atEstop").addEventListener("click", function () { state.estop = !state.estop; save(LS.estop, state.estop); toast(state.estop ? "Emergency stop ON" : "Trading resumed", state.estop ? "warn" : "ok"); render(); });
  }
  function tile(l, v, cls) { return '<div class="at-tile"><div class="at-tile-v ' + (cls || "") + '">' + esc(v) + '</div><div class="at-tile-l">' + esc(l) + "</div></div>"; }

  /* ---------------- Broker Connections ---------------- */
  function renderBrokers(el) {
    var brokers = (META.brokers || []);
    el.innerHTML =
      '<div class="at-ordbanner">The strategy engine is <strong>broker-independent</strong>. Brokers plug in behind a common adapter interface. No real credentials are requested or stored, and no live orders are placed in this milestone.</div>' +
      '<div class="at-brokers">' + brokers.map(function (b) {
        var badge = { awaiting_approval: ["Awaiting approval", "at-badge-wait"], planned: ["Planned", "at-badge-plan"], connected: ["Connected", "at-badge-on"] }[b.status] || [b.status, ""];
        return '<div class="at-broker"><div class="at-broker-h"><span class="at-broker-n">' + esc(b.label) + '</span><span class="at-badge ' + badge[1] + '">' + esc(badge[0]) + "</span></div>" +
          '<p class="at-sub">' + esc(b.note || "") + "</p>" +
          '<div class="at-caps"><span>Market data: <b>' + esc((b.capabilities || {}).market_data || "—") + "</b></span><span>Order placement: <b>" + esc((b.capabilities || {}).order_placement || "—") + "</b></span></div>" +
          '<button class="btn ghost sm" disabled title="Available in the next milestone">Connect (disabled)</button></div>';
      }).join("") + "</div>" +
      '<div class="at-card"><div class="at-sec-t">Adapter interface (for the next milestone)</div>' +
      '<pre class="at-pre">BrokerAdapter\n  .name\n  .capabilities        // { market_data, order_placement }\n  .connect(credentials)   // user-initiated, never stored by this app\n  .get_quote(symbol)\n  .place_order(order)     // disabled until a broker is authorised\n  .get_positions()\n  .get_orders()</pre>' +
      '<p class="at-sub">Upstox is awaiting account approval; an Analytics token does not grant order-placement scope. Groww is planned. Adding a broker later means implementing this interface — the strategy &amp; risk engines do not change.</p></div>';
  }

  /* ---------------- helpers ---------------- */
  function empty(t, s, go, label) { return '<div class="at-card at-muted" style="text-align:center;padding:36px"><div class="at-sec-t">' + esc(t) + "</div><p>" + esc(s) + '</p><button class="btn" data-go="' + go + '">' + esc(label) + "</button></div>"; }
  function wireEmpty(el) { el.querySelectorAll("[data-go]").forEach(function (b) { b.addEventListener("click", function () { setTab(b.dataset.go); }); }); }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();

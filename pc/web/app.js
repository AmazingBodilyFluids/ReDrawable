// ReDrawable interface. All state lives in Python (core.Engine); this page renders
// snapshot() and live() and calls window.pywebview.api for every action.
"use strict";

const api = () => window.pywebview.api;
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
let S = null;            // last snapshot
let LIVE = { pen: null }; // last live pen sample
let view = "home";
let calMode = "sheet9";
let editing = null;      // element the user is typing in: don't overwrite it from snapshots

function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.add("on");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => t.classList.remove("on"), 2600);
}

// ------------------------------------------------------------------ boot and refresh

window.addEventListener("pywebviewready", async () => {
  for (let i = 0; i < 100 && !(await api().ready()); i++) await sleep(100);
  $("#appVersion").textContent = await api().version();
  await refresh();
  if (S && !S.cfg.onboarded) Wizard.open();
  setInterval(refresh, 1000);
  liveLoop();
});
const sleep = ms => new Promise(r => setTimeout(r, ms));

let pending = false;
window.onEngineChange = () => {
  if (pending) return;
  pending = true;
  setTimeout(() => { pending = false; refresh(); }, 60);
};

async function refresh() {
  try {
    S = await api().snapshot();
  } catch (e) { return; }
  if (!S) return;
  applyOS();
  render();
}

// One page for Windows and Linux: elements carry their Linux wording in data-linux (inner HTML) and
// data-linux-tip (tooltip), and .win-only / .linux-only show on one system only (app.css).
const LINUX = () => !!(S && S.os === "linux");
const OSDESK = () => LINUX() ? "the desktop" : "Windows";
let osDone = false;
function applyOS() {
  if (osDone || !S) return;
  osDone = true;
  document.documentElement.dataset.os = S.os || "windows";
  document.documentElement.dataset.session = S.session || "";
  if (!LINUX()) return;
  Panel.PRESETS = Panel.LINUX_PRESETS;
  $("#pePreset").innerHTML = `<option value="">Choose…</option>` +
    Panel.PRESETS.map((p, i) => `<option value="${i}">${p[0]}${p[2] ? "  ·  " + (p[1] === "hold" ? "hold " : "") + p[2] : ""}</option>`).join("");
  for (const el of $$("[data-linux]")) el.innerHTML = el.dataset.linux;
  for (const el of $$("[data-linux-tip]")) el.dataset.tip = el.dataset.linuxTip;
}

async function liveLoop() {
  for (;;) {
    const visible = ["home", "calibrate", "panel"].includes(view) && !document.hidden;
    if (visible && S && S.connected) {
      try { LIVE = await api().live(); } catch (e) { LIVE = { pen: null }; }
      Ink.add(LIVE.trail);
      if (view === "panel") Duck.feed(LIVE.gev);
    } else {
      LIVE = { pen: null };
    }
    try { drawLive(); } catch (e) { console.error("live", e); }
    await sleep(visible ? 33 : 250);
  }
}

// ------------------------------------------------------------------ status text

function status() {
  if (!S) return { dot: "busy", lbl: "Starting", title: "Getting ready…", text: "" };
  const st = S.status;
  if (S.calibrating) return { dot: "busy", lbl: "Calibrating", title: S.calibrating.prompt, text: "Follow along in the calibration window." };
  if (S.connected) {
    const bits = [];
    bits.push(S.output ? `The pen is drawing in ${OSDESK()}.` : `The pen is connected but not sent to ${OSDESK()} yet.`);
    if (S.screen) bits.push("Your strokes show on the tablet screen.");
    else bits.push("The tablet screen was closed on the tablet, so your notebooks are showing.");
    return { dot: "ok", lbl: "Connected", title: S.output ? "Ready. Draw away." : "Connected", text: bits.join(" ") };
  }
  if (st.kind === "ask") return { dot: "warn", lbl: "Not paired", title: st.text, text: "This is not the tablet this app is paired with." };
  if (st.kind === "connecting") return { dot: "busy", lbl: "Connecting", title: "Connecting…", text: st.text };
  if (st.kind === "error") return { dot: "err", lbl: "Problem", title: "Couldn't connect", text: st.text };
  if (!S.cfg.onboarded) return { dot: "warn", lbl: "Setup", title: "Let's set up your tablet", text: "The setup guide walks you through it step by step." };
  const name = (S.model && S.model.name) || "Tablet";
  if (S.ssh) return { dot: "warn", lbl: "Not connected", title: `${name} detected, press Connect`,
    text: "Plugged in and answering. The model is the one this app last connected to." };
  if (S.link) return { dot: "warn", lbl: "Tablet found", title: "Plugged in, not answering",
    text: "Is developer mode on? The setup guide (?) helps." };
  return { dot: "", lbl: "Waiting", title: "No device detected",
    text: S.cfg.wifi && S.cfg.wifi_host ? `Plug in the cable, or press Connect to use Wi-Fi (${S.cfg.wifi_host}).` : "Plug in the USB cable and unlock the tablet." };
}

// ------------------------------------------------------------------ about

const RELEASES_URL = "https://github.com/AmazingBodilyFluids/ReDrawable/releases";
async function openLicences() {
  const box = $("#lic");
  box.classList.add("on");
  $("#licText").textContent = "Reading…";
  const r = await api().licences();
  const list = $("#licList");
  list.textContent = "";
  for (const [name, lic] of [["ReDrawable", "MIT"]].concat(r.summary || [])) {
    const a = document.createElement("div"), b = document.createElement("span");
    a.textContent = name; b.textContent = lic;
    list.append(a, b);
  }
  $("#licText").textContent = (r.licence || "").trim() + "\n\n" + "=".repeat(72) + "\n\n" + (r.notices || "");
  $("#licClose").focus();
}
window.addEventListener("DOMContentLoaded", () => {
  $("#licBtn").onclick = openLicences;
  $("#relBtn").onclick = () => api().open_url(RELEASES_URL);
  $("#licClose").onclick = () => $("#lic").classList.remove("on");
  $("#lic").addEventListener("keydown", e => { if (e.key === "Escape") $("#lic").classList.remove("on"); });
});

// ------------------------------------------------------------------ questions

// One small card for the two things the app must not decide alone: a tablet with an unknown SSH
// key on the cable (pair it, or leave it), and a settings file that can't be read (start afresh,
// or leave it untouched). Titles only; the reasons are in the tooltips.
let askShown = "";
function renderAsk() {
  let q = null;
  if (S.cfg_problem === "unreadable") q = { id: "cfg",
    title: "Settings file unreadable", tip: "Nothing is saved until you choose. Start afresh keeps the old file beside the new one.",
    rows: [["file", S.cfg_path]], no: "Leave it", yes: "Start afresh",
    noTip: "Nothing is written. Changes made now are lost when the app closes.", yesTip: "Default settings. The unreadable file is kept, renamed.",
    answer: yes => yes ? api().cfg_answer(true) : (askShown = "cfg-left") };
  else if (S.pair) q = { id: "pair:" + S.pair.fp,
    title: S.pair.known ? "Different tablet on the cable" : "New tablet",
    tip: S.pair.known ? "Its key is not the one this app paired with. Pair only if it is yours, for example after a reset."
                      : "Not on the tablet's usual cable address, so the app asks first.",
    rows: (S.pair.known ? [["paired", S.paired_fp]] : []).concat([["now", S.pair.fp], ["at", S.pair.host]]),
    no: "Ignore", yes: "Pair this tablet", noTip: "Nothing changes. The app leaves this tablet alone.",
    yesTip: "Trust this tablet from now on. Wi-Fi is switched off until you turn it on again.",
    answer: yes => api().pair_answer(yes) };
  const box = $("#ask");
  if (!q || askShown === q.id || (q.id === "cfg" && askShown === "cfg-left")) {
    if (!q) askShown = "";
    box.classList.remove("on");
    return;
  }
  if (box.dataset.q === q.id && box.classList.contains("on")) return;
  box.dataset.q = q.id;
  $("#askTitle").textContent = q.title;
  $("#askTitle").dataset.tip = q.tip;
  const rows = $("#askRows");
  rows.textContent = "";
  for (const [k, v] of q.rows) {
    const a = document.createElement("i"), b = document.createElement("span");
    a.textContent = k; b.textContent = v || "?";
    rows.append(a, b);
  }
  const no = $("#askNo"), yes = $("#askYes");
  no.textContent = q.no; yes.textContent = q.yes; no.dataset.tip = q.noTip; yes.dataset.tip = q.yesTip;
  const done = async v => { askShown = q.id; box.classList.remove("on"); await q.answer(v); refresh(); };
  no.onclick = () => done(false);
  yes.onclick = () => done(true);
  box.classList.add("on");
  no.focus();
}

// ------------------------------------------------------------------ render

// The status bar: the tablet, how it is connected, and what needs doing (with the button for it).
function smoothText(v) { v = +v || 0; return v ? Math.round(v * 100) + "%" : "Off"; }

function statusBar(s) {
  const uncal = S.connected && !S.calibrating && !S.calibration;
  $("#sbDot").className = "dot " + (S.connected && (uncal || !S.output) ? "warn" : s.dot);
  $("#sbName").textContent = S.device && S.connected ? S.model.name + (S.model.verified ? "" : " (beta)") : s.lbl;
  const r = S.pen_rate;
  // how it is connected stays in the bar; the address, kernel and pen rate are a hover away
  $("#sbMeta").textContent = S.connected ? (S.via === "wifi" ? "Wi-Fi" : "USB") : "";
  const detail = S.connected
    // two lines at most (Ted): address and pen rate, then the kernel, which is one long word
    ? [[S.via === "wifi" ? S.cfg.wifi_host : S.cfg.host, r && r.tablet ? `pen ${r.tablet} Hz` : ""].filter(Boolean).join(" · "),
       S.device && S.device.kernel ? "kernel " + S.device.kernel : ""].filter(Boolean).join("\n")
    : S.ssh ? S.cfg.host : "";
  $("#sbName").dataset.tip = $("#sbMeta").dataset.tip = detail;
  // the tablet's battery (Ted, 2026-12-08), as the tablet screen reports it
  const bat = S.battery, bEl = $("#sbBat");
  bEl.hidden = !bat;
  if (bat) {
    const chg = bat.status === "charging", full = bat.status === "full";
    $("#sbBatV").textContent = bat.pct + "%" + (chg ? " ⚡" : "");
    bEl.querySelector(".bat > i").style.width = bat.pct + "%";
    // coloured by charge (Ted, 2026-12-08): green above 40%, amber down to 16%, red at 15% and below
    bEl.classList.toggle("ok", bat.pct > 40);
    bEl.classList.toggle("mid", bat.pct > 15 && bat.pct <= 40);
    bEl.classList.toggle("low", bat.pct <= 15);
    bEl.dataset.tip = "Tablet battery " + bat.pct + "%" + (chg ? ", charging" : full ? ", full" : "");
  }
  $("#sbCal").hidden = !uncal;
  $("#sbMsg").textContent = S.connected ? (S.output ? "" : "Pen paused") : s.title;
  $("#sbMsg").dataset.tip = S.connected ? "" : s.text || "";
  // always the same two controls: Connect / Disconnect, and Wi-Fi on or off
  const c = $("#sbConn");
  c.textContent = S.connected ? "Disconnect" : S.status.kind === "connecting" ? "Connecting…" : "Connect";
  c.disabled = !S.connected && S.status.kind === "connecting";
  if (document.activeElement !== $("#sbWifi")) $("#sbWifi").checked = !!S.cfg.wifi;
  if (document.activeElement !== $("#setWifi")) $("#setWifi").checked = !!S.cfg.wifi;
  // Settings > Tablet: which tablet this computer is paired with
  const fp = S.paired_fp || "", short = fp.length > 22 ? fp.slice(7, 13) + "…" + fp.slice(-4) : fp;
  $("#tabName").textContent = fp ? S.model.name : "No tablet paired";
  $("#tabKey").textContent = fp ? [S.cfg.paired_at ? "paired " + S.cfg.paired_at : "", "key SHA256 " + short].filter(Boolean).join(" · ") : "The setup guide (?) pairs one";
  $("#tabKey").dataset.tip = fp;
  if (!$("#tabForget").classList.contains("rec")) $("#tabForget").hidden = !fp && !S.has_key;
  $("#tabWifi").textContent = S.cfg.wifi ? (S.cfg.wifi_host || "") : "off";
}

async function allowUinput() {
  $("#uinputBtn").disabled = true;
  try {
    const r = await api().setup_uinput();
    toast(r.msg);
  } finally { $("#uinputBtn").disabled = false; refresh(); }
}

function render() {
  const s = status();
  renderAsk();
  if (S.cfg_problem === "backup" && !render.backupTold) {
    render.backupTold = true;
    toast("Settings file was unreadable: the backup is in use");
    api().cfg_answer(false);
  }
  if (LINUX()) {
    $("#uinputState").textContent = S.uinput_ok ? "Allowed" : "Not allowed yet: the pen can't reach the desktop";
    $("#uinputBtn").hidden = !!S.uinput_ok;
  }
  statusBar(s);

  $("#sbWifi").closest("label").dataset.tip = (S.cfg.wifi
    ? (S.via === "wifi" && S.connected ? `Connected to ${S.cfg.wifi_host}.` : `Last seen at ${S.cfg.wifi_host || "?"}. Unplugged, press Connect.`) + " Never connects by itself."
    : "Turn on with the cable in.") + " Trusted networks only.";

  if (document.activeElement !== $("#sbPen")) $("#sbPen").checked = !!S.output;
  $("#sbPen").disabled = !S.connected;
  if (document.activeElement !== $("#sbSnap")) $("#sbSnap").checked = !!S.cfg.snap;
  for (const [cls, flag, side] of SIDE_SEGS) for (const seg of $$(cls)) {
    const v = S.cfg[flag] === false ? "off" : S.cfg[side] || "right";
    for (const b of $$("button", seg)) b.classList.toggle("on", b.dataset.v === v);
  }
  // front light: the level in use, else the one saved for next time
  const lv = S.light ?? S.cfg.light_level;
  $("#lightRow").hidden = !S.model.frontlight;
  if (document.activeElement !== $("#lightR")) {
    $("#lightR").value = lv ?? 0; paintRange($("#lightR"));
    $("#lightV").textContent = lv == null ? "yours" : lv ? lv + "%" : "off";
  }

  for (const r of $$(".tabRowPanel")) r.classList.toggle("is-off", S.cfg.panel === "off");
  for (const r of $$(".tabRowMask")) r.classList.toggle("is-off", S.cfg.mask_panel === false);
  for (const r of $$(".tabRowTrace")) r.classList.toggle("is-off", S.cfg.trace_panel === false);

  if (Date.now() > themeHold) applyTheme(S.cfg.theme || "intaglio");

  renderHw();
  // bound settings
  for (const el of $$("[data-key]")) {
    const k = el.dataset.key, v = S.cfg[k];
    if (el === editing) continue;
    if (el.classList.contains("seg")) {
      for (const b of $$("button", el)) b.classList.toggle("on", b.dataset.v === String(v));
    } else if (el.type === "checkbox") el.checked = !!v;
    else if (el.type === "range") { el.value = v; paintRange(el); }
    else if (el.tagName === "SELECT" && k === "monitor") fillMonitors(el);
    else el.value = v ?? "";
  }
  $("#gammaV").textContent = (+S.cfg.gamma).toFixed(2);
  $("#threshV").textContent = Math.round(S.cfg.threshold * 100) + "%";
  $("#smoothV").textContent = smoothText(S.cfg.pressure_smooth);
  $("#tpSpeedV").textContent = (+S.cfg.touchpad_speed).toFixed(1) + "×";
  const pr = S.pen_rate;
  $("#rateText").textContent = pr && pr.tablet ? [`Pen ${pr.tablet} Hz`, pr.pc ? `PC ${pr.pc} Hz` : "",
    pr.per_read ? `${pr.per_read} / ${pr.per_read_max} per read` : "", pr.wait_ms != null ? `wait ≤ ${pr.wait_ms} ms` : ""].filter(Boolean).join(" · ")
    : "Draw a few fast strokes to measure";
  $("#paperV").textContent = (+S.cfg.paper_mm).toFixed(1).replace(/\.0$/, "") + " mm";
  $("#traceV").textContent = Math.round(S.cfg.trace_opacity * 100) + "%";
  renderTraces();
  $("#maskConV").textContent = "×" + (S.cfg.mask_contrast || 1);
  $("#maskStrV").textContent = Math.round((S.cfg.mask_strength ?? 1) * 100) + "%";
for (const b of $$("#viewTogs button")) b.classList.toggle("on", S.cfg[b.dataset.flag] !== false);
  $("#maskInv").classList.toggle("on", !!S.cfg.mask_invert);
  renderMasks();
  $("#maskInfo").textContent = !S.cfg.mask_active ? "" : S.mask_pct ? `${S.mask_pct}% of the screen masked` : "Nothing masked";
  $("#maskModeTx").dataset.tip = S.cfg.mask_mode === "gate"
    ? "Grey needs a firmer press before ink starts."
    : "Grey lightens the stroke: mid grey gives half the pressure.";
  if (document.activeElement !== $("#trailR")) { $("#trailR").value = trailToSlider(S.cfg.trail_ms); paintRange($("#trailR")); }
  $("#trailV").textContent = trailText(S.cfg.trail_ms);
  $("#fitSeg").hidden = hybridCfg(); $("#fitSegH").hidden = !hybridCfg();
  $("#fitTx").dataset.tip = ({
    crop: "The whole display; a slice of the tablet goes unused.",
    letterbox: "The whole tablet; part of the display is out of reach.",
    stretch: "Stretched to fit. Warning: strokes come out slightly warped.",
  }[fitNow()] || "") + (hybridCfg() ? " Hybrid's own setting; no Stretch there." : "");
  const a = S.cfg.area;
  $("#areaText").textContent = `left ${pct(a[0])} · top ${pct(a[1])} · right ${pct(a[2])} · bottom ${pct(a[3])}`;
  $("#ratios").innerHTML = ratiosHtml();

  const ago = t => Math.max(0, Math.round(Date.now() / 1000 - t));
  const sl = S.snap_last;
  $("#snapLast").textContent = sl ? `Last snap: ${sl.text}, ${ago(sl.at)} s ago` : "";
  const la = S.last_action;
  $("#lastAction").textContent = (la ? `Last from the tablet: ${la.action} (${ago(la.at)} s ago).` : "") +
    (S.held_keys && S.held_keys.length ? ` Held down now: ${S.held_keys.join(", ")}.` : "");
  const log = $("#scrLog");
  log.textContent = (S.screen_log || []).join("\n") || "Nothing yet.";
  log.scrollTop = log.scrollHeight;

  renderCalibration();
  Panel.render();
  drawStatic();
  drawCurve();
  Scr.draw();
  if (Wizard.isOpen) Wizard.render();
  Cal.render();
}

const pct = v => Math.round(v * 100) + "%";

function button(text, cls, fn) {
  const b = document.createElement("button");
  b.className = "btn " + cls;
  b.textContent = text;
  b.onclick = fn;
  return b;
}

// a title bar switch: lit when on; its tooltip names it and says what it does
function setTbt(id, on, enabled, name, what) {
  const b = $(id);
  b.classList.toggle("on", on);
  b.disabled = !enabled;
  b.setAttribute("aria-pressed", on);
  b.dataset.tip = `${name}: ${on ? "on" : "off"}${enabled ? "" : " (connect the tablet first)"}. Click to turn it ${on ? "off" : "on"}; ${what}.`;
  b.setAttribute("aria-label", name);
}

function fillMonitors(el) {
  const sig = JSON.stringify(S.monitors);
  if (el.dataset.sig !== sig) {
    el.innerHTML = S.monitors.map(m => `<option value="${m.index}">${m.label}</option>`).join("");
    el.dataset.sig = sig;
  }
  el.value = S.cfg.monitor;
}

function paintRange(el) {
  const p = (el.value - el.min) / (el.max - el.min) * 100;
  el.style.setProperty("--p", p + "%");
}

// ------------------------------------------------------------------ inputs

async function setKey(k, v) {
  S.cfg[k] = v;
  await api().set(k, v);
}

document.addEventListener("change", e => {
  const el = e.target.closest("[data-key]");
  if (!el || el.classList.contains("seg")) return;
  let v = el.type === "checkbox" ? el.checked : el.value;
  if (el.dataset.type === "int") v = parseInt(v, 10);
  if (el.dataset.type === "float") v = parseFloat(v);
  setKey(el.dataset.key, v).then(() => { if (el.type === "checkbox") refresh(); });  // a switch may show elsewhere too
  if (el.dataset.key === "auto_connect" && v) api().connect();
});
document.addEventListener("input", e => {
  const el = e.target;
  if (el.type === "range" && el.dataset.key) {
    paintRange(el);
    const v = el.dataset.type === "int" ? parseInt(el.value, 10) : parseFloat(el.value);
    S.cfg[el.dataset.key] = v;
    if (el.dataset.key === "paper_mm") $("#paperV").textContent = v.toFixed(1).replace(/\.0$/, "") + " mm";
    if (el.dataset.key === "trace_opacity") $("#traceV").textContent = Math.round(v * 100) + "%";
    if (el.dataset.key === "mask_contrast") { $("#maskConV").textContent = "×" + v; Scr.draw(); }
    if (el.dataset.key === "mask_strength") { $("#maskStrV").textContent = Math.round(v * 100) + "%"; Scr.draw(); }
    if (el.dataset.key === "gamma") $("#gammaV").textContent = v.toFixed(2);
    if (el.dataset.key === "threshold") $("#threshV").textContent = Math.round(v * 100) + "%";
    if (el.dataset.key === "pressure_smooth") $("#smoothV").textContent = smoothText(v);
    if (el.dataset.key === "touchpad_speed") $("#tpSpeedV").textContent = v.toFixed(1) + "×";
    if (el.dataset.key === "hw_pause_ms") $("#hwPauseV").textContent = (v / 1000).toFixed(1) + " s";
    drawCurve();
    clearTimeout(el._t);
    el._t = setTimeout(() => api().set(el.dataset.key, v), 120);
  }
});
document.addEventListener("focusin", e => { if (e.target.matches("input.input")) editing = e.target; });
document.addEventListener("focusout", e => { if (e.target === editing) editing = null; });
for (const seg of $$(".seg[data-key]")) {
  seg.addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b || b.classList.contains("na")) return;   // .na: shown but not a choice here (Stretch in Hybrid)
    for (const x of $$("button", seg)) x.classList.toggle("on", x === b);
    setKey(seg.dataset.key, b.dataset.v).then(refresh);
  });
}
// Panel & gestures: a sub-page per kind of tablet panel, and one for gestures. Shortcuts and
// Gestures have the panel editor's picture beside them; Mask and Tracing borrow Home's picture
// (the same element, moved over), so the mask and the image can be dragged into place there.
let peTab = "panels";
function placePreview() {
  const here = view === "panel" && ["mask", "trace", "hybrid"].includes(peTab), prev = $("#homePrev");
  const to = $(here ? "#view-panel .home-split" : "#view-home .home-split");
  if (prev.parentNode !== to) to.appendChild(prev);
  $(".pe-preview").hidden = here;
}
function setPeTab(v) {
  peTab = v;
  if (v !== "panels") Panel.closeCard();
  for (const x of $$("#peTabs button")) x.classList.toggle("on", x.dataset.v === v);
  for (const p of $$(".pe-panels")) p.hidden = v !== "panels";
  for (const p of $$(".pe-gestures")) p.hidden = v !== "gestures";
  for (const p of $$(".pe-prof")) p.hidden = v !== "panels" && v !== "gestures";
  for (const p of $$(".pe-mask")) p.hidden = v !== "mask";
  for (const p of $$(".pe-trace")) p.hidden = v !== "trace";
  for (const p of $$(".pe-hybrid")) p.hidden = v !== "hybrid";
  placePreview();
  requestAnimationFrame(() => { Scr.draw(); Panel.sig = ""; if (S) Panel.render(); });
}
for (const b of $$("#peTabs button")) b.onclick = () => setPeTab(b.dataset.v);
for (const b of $$("#viewTogs button")) b.onclick = () => setKey(b.dataset.flag, S.cfg[b.dataset.flag] === false).then(refresh);
$("#sbPen").onchange = e => { S.output = e.target.checked; render(); api().set_output(S.output); };
// a panel's side, or off: the mask panel (mask_side + mask_panel), the tracing image panel
const SIDE_SEGS = [[".maskSide", "mask_panel", "mask_side"], [".traceSide", "trace_panel", "trace_side"]];
for (const [cls, flag, side] of SIDE_SEGS) for (const seg of $$(cls)) {
  seg.addEventListener("click", async e => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.v === "off") await setKey(flag, false);
    else { await setKey(side, b.dataset.v); await setKey(flag, true); }
    refresh();
  });
}
$("#lightR").addEventListener("input", e => {
  paintRange(e.target);
  $("#lightV").textContent = +e.target.value ? e.target.value + "%" : "off";
});
$("#lightR").addEventListener("change", e => { api().set_light(+e.target.value); e.target.blur(); });
$("#sbSnap").onchange = e => setKey("snap", e.target.checked).then(refresh);

function setArea(a) { setKey("area", a.map(v => Math.round(v * 1000) / 1000)).then(refresh); }

// ------------------------------------------------------------------ navigation

function go(v) {
  if (v !== view) Panel.closeCard();
  if (v !== view) Duck.seen = -1;  // the duck acts only on gestures made while its page shows
  view = v;
  for (const n of $$(".nav[data-view]")) n.classList.toggle("on", n.dataset.view === v);
  for (const s of $$(".view")) s.classList.toggle("on", s.id === "view-" + v);
  placePreview();
  requestAnimationFrame(() => { drawStatic(); drawCurve(); Scr.draw(); Panel.sig = ""; if (S) Panel.render(); });
}
for (const n of $$(".nav[data-view]")) n.onclick = () => go(n.dataset.view);
$("#sbCal").onclick = () => go("calibrate");

// ------------------------------------------------------------------ theme (Settings, web/themes.css)

// [key, name, swatch background, swatch accent]
const THEMES = [["default", "Navy", "#060e17", "#C4A882"], ["graphite", "Graphite", "#101215", "#d8bb8a"],
                ["ledger", "Ledger", "#f4f1e8", "#1f5c45"], ["intaglio", "Intaglio", "#0e1a15", "#cfb57a"]];
let theme = null;
let themeHold = 0;  // after a click, ignore snapshots taken before the new theme was saved

function applyTheme(t) {
  if (t === theme) return;
  theme = t;
  document.documentElement.dataset.theme = t;
  for (const b of $$("#themes button")) {
    b.classList.toggle("on", b.dataset.t === t);
    b.setAttribute("aria-checked", b.dataset.t === t);
  }
  $("#themeName").textContent = (THEMES.find(x => x[0] === t) || [, "Navy"])[1];
  themeColors();
  requestAnimationFrame(() => { drawStatic(); drawCurve(); Panel.sig = ""; if (S) Panel.render(); });
}
$("#themes").innerHTML = THEMES.map(([k, name, bg, acc]) =>
  `<button role="radio" data-t="${k}" aria-label="${name} theme"><i style="--sw-bg:${bg};--sw-acc:${acc}"></i>${name}</button>`).join("");
for (const b of $$("#themes button")) b.onclick = () => {
  themeHold = Date.now() + 1500;
  applyTheme(b.dataset.t);
  api().set("theme", b.dataset.t);
};

// ------------------------------------------------------------------ window edges and maximise

// The window has no frame, so grips along its edges resize it: Python reads the real cursor on
// each move (winextras.Resizer). One call in flight at a time; resize_end makes the last move.
for (const g of $$(".grips i")) g.onmousedown = async e => {
  if (e.button !== 0) return;
  e.preventDefault();
  let busy = false;
  const move = async () => {
    if (busy) return;
    busy = true;
    await api().resize_move();
    busy = false;
  };
  const up = () => {
    removeEventListener("mousemove", move);
    removeEventListener("mouseup", up);
    api().resize_end();
  };
  addEventListener("mousemove", move);
  addEventListener("mouseup", up);
  await api().resize_start(g.dataset.edge);
};
async function toggleMax() {
  document.documentElement.classList.toggle("maxed", await api().win_toggle_max());
}

// ------------------------------------------------------------------ aspect ratios

// Shapes as width:height, named when close to a common one (within 1.5%), else as n:1.
const RATIOS = [[1, 1], [5, 4], [4, 3], [3, 2], [16, 10], [5, 3], [16, 9], [2, 1], [21, 9], [32, 9]];
function ratioText(x) {
  if (!(x > 0) || !isFinite(x)) return "";
  const tall = x < 1, r = tall ? 1 / x : x;
  const m = RATIOS.find(([a, b]) => Math.abs(r / (a / b) - 1) < 0.015);
  if (m) return tall ? `${m[1]}:${m[0]}` : `${m[0]}:${m[1]}`;
  return tall ? `1:${r.toFixed(2)}` : `${r.toFixed(2)}:1`;
}
const areaAspect = a => S.aspect * (a[2] - a[0]) / (a[3] - a[1]);
// Hybrid keeps its own Fit (Whole tablet unless Fill is chosen, never Stretch): core.build_mapper
const hybridCfg = () => S.cfg.input_mode === "hybrid";
const fitNow = () => hybridCfg() ? (S.cfg.hybrid_fit === "crop" ? "crop" : "letterbox") : S.cfg.fit;
function monitorNow() {
  return (S.monitors || []).find(m => m.index === S.cfg.monitor) || (S.monitors || [])[0];
}
function ratiosHtml() {
  // upright Hybrid: the area's shape as the tablet is held
  const up = hybridCfg() && Hybrid.turned(), fit = fitNow();
  const m = monitorNow(), A = up ? 1 / areaAspect(S.cfg.area) : areaAspect(S.cfg.area), D = m ? m.w / m.h : A;
  let out = `<span><b>active area</b> ${ratioText(A)}</span>` + (m ? `<span><b>display</b> ${ratioText(D)} · ${m.w} × ${m.h}</span>` : "");
  if (Math.abs(A / D - 1) < 0.015) return out + "<span>same shape: nothing cut off or stretched</span>";
  if (fit === "stretch")
    return out + `<span class="warn"><b>stretched</b> ×${(D > A ? D / A : A / D).toFixed(2)} ${D > A ? "wider" : "taller"}: strokes slightly warped</span>`;
  if (fit === "letterbox") return out + `<span><b>reachable</b> a ${ratioText(A)} part of the display</span>`;
  return out + `<span><b>used</b> a ${ratioText(D)} part of the area</span>`;
}

// ------------------------------------------------------------------ tablet preview canvases

// The tablet's body and paper screen keep their own colours; the rest follows the theme (themeColors).
const C = { bg: "#060e17", body: "#0f1d2c", screen: "#e9e6dc", screenEdge: "#23364a", used: "rgba(74,158,224,0.28)",
            usedEdge: "#4A9EE0", area: "#C4A882", pen: "#4A9EE0", down: "#e5484d", eraser: "#ff9d52", text: "rgba(255,255,255,0.5)",
            grid: "rgba(255,255,255,0.06)", frame: "rgba(196,168,130,0.18)", marker: "#fff", mono: "'IBM Plex Mono', Consolas, monospace" };

function themeColors() {
  const css = getComputedStyle(document.documentElement), v = n => css.getPropertyValue(n).trim();
  Object.assign(C, { bg: v("--bg"), used: v("--accent2-b"), usedEdge: v("--accent2"), area: v("--accent"), pen: v("--accent2"),
                     text: v("--dim2"), grid: v("--border2"), frame: v("--accent-b"), marker: v("--ink"), mono: v("--f-mono") });
}

function fitCanvas(cv) {
  const r = cv.getBoundingClientRect(), d = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(r.width * d) || cv.height !== Math.round(r.height * d)) {
    cv.width = Math.round(r.width * d);
    cv.height = Math.round(r.height * d);
  }
  const ctx = cv.getContext("2d");
  ctx.setTransform(d, 0, 0, d, 0, 0);
  return [ctx, r.width, r.height];
}

function frameRect(w, h) {
  const aspect = S ? S.aspect : 4 / 3, pad = 34;
  let fw = w - 2 * pad, fh = h - 2 * pad;
  if (fw / fh > aspect) fw = fh * aspect; else fh = fw / aspect;
  return { x: (w - fw) / 2, y: (h - fh) / 2, w: fw, h: fh };
}

// The largest size, from base down to min, at which a label fits w x h in up to three lines without
// breaking a word, and its lines. The tablet does the same with its own font (fitSize in the QML).
const fitCtx = document.createElement("canvas").getContext("2d");
function fitLabel(t, w, h, base, min, weight, family) {
  const words = String(t ?? "").split(/\s+/).filter(Boolean);
  const wrapAt = (size, hard) => {
    fitCtx.font = `${weight || ""} ${size}px ${family}`;
    const sp = fitCtx.measureText(" ").width, lines = [];
    let cur = "", cw = 0;
    for (let word of words) {
      let x = fitCtx.measureText(word).width;
      if (x > w && !hard) return null;
      if (cur && cw + sp + x <= w) { cur += " " + word; cw += sp + x; continue; }
      if (cur) lines.push(cur);
      while (x > w && word.length > 1) {   // only at the minimum size: a long word breaks
        let n = word.length - 1;
        while (n > 1 && fitCtx.measureText(word.slice(0, n)).width > w) n--;
        lines.push(word.slice(0, n)); word = word.slice(n); x = fitCtx.measureText(word).width;
      }
      cur = word; cw = x;
    }
    if (cur) lines.push(cur);
    return lines;
  };
  for (let size = base; size > min; size--) {
    const lines = wrapAt(size, false);
    if (lines && lines.length <= 3 && lines.length * size * 1.2 <= h) return { size, lines: lines.length ? lines : [""] };
  }
  const lines = wrapAt(min, true).slice(0, 3);
  return { size: min, lines: lines.length ? lines : [""] };
}
function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

// A small label on the picture, anchored at a corner of its box (right / bottom: anchored there).
function tag(ctx, text, x, y, col, right, bottom) {
  ctx.font = `600 10.5px ${C.mono}`;
  const w = ctx.measureText(text).width + 14, h = 19, tx = right ? x - w : x, ty = bottom ? y - h : y;
  ctx.globalAlpha = 0.88; ctx.fillStyle = C.bg; roundRect(ctx, tx, ty, w, h, 3); ctx.fill(); ctx.globalAlpha = 1;
  ctx.fillStyle = col; ctx.textBaseline = "middle"; ctx.fillText(text, tx + 7, ty + h / 2 + 0.5); ctx.textBaseline = "alphabetic";
}

// Hybrid mode: the keyboard and touchpad the tablet shows, drawn from the same numbers as the tablet's
// kbLayout (tablet/companion/companion_qml.cpp; screen 2160x1620, keep the two in step).
const Hybrid = {
  M: 20, ROW_H: 120, TAB: 84, PAD_BTN: 130,
  TOP: ["esc", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12", "printscreen", "insert", "delete"],
  TOP_LABEL: { esc: "Esc", printscreen: "PrtSc", insert: "Ins", delete: "Del" },
  BAR: ["volumeup", "volumedown", "volumemute", "playpause"],
  BAR_LABEL: { volumeup: "V+", volumedown: "V−", volumemute: "M", playpause: "▶" },
  ROWS: [
    [["`", "`"], ["1", "1"], ["2", "2"], ["3", "3"], ["4", "4"], ["5", "5"], ["6", "6"], ["7", "7"], ["8", "8"], ["9", "9"],
     ["0", "0"], ["-", "-"], ["=", "="], ["Bksp", "backspace", 2]],
    [["Tab", "tab", 1.5], ["Q", "q"], ["W", "w"], ["E", "e"], ["R", "r"], ["T", "t"], ["Y", "y"], ["U", "u"], ["I", "i"],
     ["O", "o"], ["P", "p"], ["[", "["], ["]", "]"], ["\\", "\\", 1.5]],
    [["Caps", "capslock", 1.75], ["A", "a"], ["S", "s"], ["D", "d"], ["F", "f"], ["G", "g"], ["H", "h"], ["J", "j"],
     ["K", "k"], ["L", "l"], [";", ";"], ["'", "'"], ["Enter", "enter", 2.25]],
    [["Shift", "shift", 2.25], ["Z", "z"], ["X", "x"], ["C", "c"], ["V", "v"], ["B", "b"], ["N", "n"], ["M", "m"],
     [",", ","], [".", "."], ["/", "/"], ["Shift", "shift", 2.75]],
    [["Ctrl", "ctrl", 1.5], ["Win", "win", 1.25], ["Alt", "alt", 1.25], ["", "space", 5.5], ["Alt", "alt", 1.25],
     ["Ctrl", "ctrl", 1.25], ["←", "left"], ["↑", "up"], ["→", "right"]],
  ],
  // the picture shows the keyboard in hybrid, except where the drawing area is being set up (Mask, Tracing)
  // ...and always on the Hybrid tab, whatever mode the tablet is in: stickers and top-row keys are set there
  on() { return !!S && (view === "panel" ? peTab === "hybrid" : S.cfg.input_mode === "hybrid"); },
  turned() { return false; },   // Hybrid follows the screen's own orientation (0.16.0: no rotate button)
  // every box in the tablet's own pixels of the (turned) frame: {x, y, w, h, t: label, n: key name, k: kind}
  layout() {
    const turned = this.turned(), [VW, VH] = S.view || [2160, 1620], W = turned ? VH : VW, H = turned ? VW : VH, M = this.M;
    const u = (W - 2 * M) / 15, land = W > H, rh = land ? u : Math.round(u * 1.1);
    const ky = land ? M + this.ROW_H : H - this.TAB - 8 - 5 * rh, out = [];
    this.ROWS.forEach((row, r) => {
      let x = M;
      for (const [t, n, wu] of row) {
        const w = (wu || 1) * u;
        if (n === "up") {
          out.push({ x, y: ky + r * rh, w, h: rh / 2, t: "↑", n: "up", k: "key" });
          out.push({ x, y: ky + r * rh + rh / 2, w, h: rh / 2, t: "↓", n: "down", k: "key" });
        } else out.push({ x, y: ky + r * rh, w, h: rh, t, n, k: "key" });
        x += w;
      }
    });
    const rowY = land ? M : ky - this.ROW_H, cw = (W - 2 * M) / this.TOP.length;
    const custom = S.cfg.kb_top || {};
    this.TOP.forEach((n, i) => out.push({ x: M + i * cw, y: rowY, w: cw, h: this.ROW_H,
      t: custom[n] ? (custom[n].t || custom[n].keys) : this.TOP_LABEL[n] || n.toUpperCase(), n, k: "top" }));
    const my = (land ? H : rowY - M) - this.TAB * this.BAR.length;   // the media column, left edge
    this.BAR.forEach((n, i) => out.push({ x: 0, y: my + i * this.TAB, w: this.TAB, h: this.TAB, t: this.BAR_LABEL[n], n, k: "bar" }));
    out.push({ x: W - 2 * this.TAB, y: H - this.TAB, w: this.TAB, h: this.TAB, t: S.cfg.kb_highlight ? "■" : "A", n: "hilite", k: "bar" });
    out.push({ x: W - this.TAB, y: H - this.TAB, w: this.TAB, h: this.TAB, t: "✐", n: "mode", k: "bar" });
    out.push({ x: W - 3 * this.TAB, y: H - this.TAB, w: this.TAB, h: this.TAB, t: S.cfg.swipe_type === false ? "~̸" : "~", n: "swipe", k: "bar" });
    out.push({ x: W - 4 * this.TAB, y: H - this.TAB, w: this.TAB, h: this.TAB, t: S.cfg.kb_ink ? "✎" : "✎̸", n: "ink", k: "bar" });
    if (S.cfg.hw_enabled)   // handwriting is experimental: its button only shows once it is switched on
      out.push({ x: W - 5 * this.TAB, y: H - this.TAB, w: this.TAB, h: this.TAB, t: S.cfg.hw_write ? "✍" : "✍̸", n: "write", k: "bar" });
    let pad;
    if (land) { const py = ky + 5 * rh + M, pw = Math.min(W * 0.5, 1100); pad = { x: (W - pw) / 2, y: py, w: pw, h: H - M - py }; }
    else pad = { x: this.TAB, y: M, w: W - 2 * this.TAB, h: rowY - 2 * M };   // media column left, light bar right
    pad.h -= this.PAD_BTN;   // the left and right mouse buttons, under the pad (held while a finger rests there)
    out.push(Object.assign(pad, { t: "", n: "pad", k: "pad" }));
    out.push({ x: pad.x, y: pad.y + pad.h, w: pad.w / 2, h: this.PAD_BTN, t: "", n: "padleft", k: "pbtn" });
    out.push({ x: pad.x + pad.w / 2, y: pad.y + pad.h, w: pad.w / 2, h: this.PAD_BTN, t: "", n: "padright", k: "pbtn" });
    if (land) {  // stickers: the space either side of the pad (left of it the media column, right the bottom buttons)
      out.push({ x: this.TAB + M, y: pad.y, w: pad.x - M - (this.TAB + M), h: pad.h + this.PAD_BTN, t: "", n: "left", k: "sticker" });
      out.push({ x: pad.x + pad.w + M, y: pad.y, w: W - this.TAB - M - (pad.x + pad.w + M), h: H - this.TAB - M - pad.y, t: "", n: "right", k: "sticker" });
    }
    // the front light: a strip on the right edge, the media column's mirror; on the tablet a finger
    // swiping up or down there sets the light and shows a gauge (nothing is drawn here)
    if (land) out.push({ x: W - this.TAB, y: pad.y, w: this.TAB, h: H - this.TAB - M - pad.y, t: "", n: "light", k: "light" });
    else { const lb = rowY - M, lh = this.TAB * this.BAR.length;
      out.push({ x: W - this.TAB, y: lb - lh, w: this.TAB, h: lh, t: "", n: "light", k: "light" }); }
    return { W, H, boxes: out };
  },
  // frame fractions (fx, fy) -> a point on the picture's screen rectangle f. Home draws the turned
  // (upright) screen upright, as it is held; a landscape picture shows it turned, as the glass has it.
  rot(f) { return this.turned() && f.w > f.h; },
  toView(f, fx, fy) {
    return this.rot(f) ? [f.x + (1 - fy) * f.w, f.y + fx * f.h] : [f.x + fx * f.w, f.y + fy * f.h];
  },
  fromView(f, p, q) {  // the pen's view fractions -> frame fractions, for an upright picture
    return this.turned() && f.w <= f.h ? [q, 1 - p] : [p, q];
  },
  box(f, L, b) {  // a box of the layout as a rectangle on the picture
    const [x0, y0] = this.toView(f, b.x / L.W, b.y / L.H), [x1, y1] = this.toView(f, (b.x + b.w) / L.W, (b.y + b.h) / L.H);
    return [Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0)];
  },
  // ---- stickers (cfg stickers: side -> version); the images come from the app as PNG data URLs
  stickers: {}, stickerSig: "",
  loadStickers() {
    const sig = JSON.stringify(S.cfg.stickers || {});
    if (sig === this.stickerSig) return;
    this.stickerSig = sig;
    api().sticker_images().then(m => {
      for (const [side, url] of Object.entries(m || {})) {
        const im = new Image();
        im.onload = () => { this.stickers = { ...this.stickers, [side]: im }; Scr.draw(); if (view === "panel") Panel.draw(); };
        im.src = url;
      }
      this.stickers = {};
    });
  },
  drawSticker(ctx, f, L, b) {
    const im = this.stickers[b.n];
    if (!im || !im.width) return;
    // scale (cfg sticker_fx): about the space's centre; above 100% it covers part of the keys and pad
    const sc = Math.max(0.2, Math.min(2, (this.stickerFx(b.n).scale || 100) / 100));
    const [x, y, w, h] = this.box(f, L, b), r = this.rot(f), bw = (r ? h : w) * sc, bh = (r ? w : h) * sc;
    const k = Math.min(bw / im.width, bh / im.height), dw = im.width * k, dh = im.height * k;
    ctx.save(); ctx.translate(x + w / 2, y + h / 2);
    if (r) ctx.rotate(Math.PI / 2);
    ctx.drawImage(im, -dw / 2, -dh / 2, dw, dh); ctx.restore();
  },
  // a JPEG / PNG / SVG file -> a PNG no bigger than the tablet's sticker space, colour and transparency kept
  pickSticker(side) {
    api().pick_sticker().then(got => {
      if (!got) return;
      if (got.error) { toast(got.error); return; }
      const im = new Image();
      im.onerror = () => toast("Couldn't read that image");
      im.onload = () => {
        let iw = im.naturalWidth || im.width, ih = im.naturalHeight || im.height;
        if (!iw || !ih) { iw = ih = 600; }   // an SVG without a size of its own
        const k = Math.min(1, 640 / iw, 900 / ih), cv = document.createElement("canvas");
        cv.width = Math.max(1, Math.round(iw * k)); cv.height = Math.max(1, Math.round(ih * k));
        cv.getContext("2d").drawImage(im, 0, 0, cv.width, cv.height);   // no background: transparent stays transparent
        const src = cv.toDataURL("image/png"), fx = this.stickerFx(side);
        api().set_sticker(side, this.adjust(cv, fx), src, fx).then(ok => { if (!ok) toast("Couldn't save the sticker"); refresh(); });
      };
      im.src = got.url;
    });
  },
  stickerFx(side) {  // cfg sticker_fx: side -> {brightness, contrast, saturation, scale} in %, 100 = as picked
    const fx = (S.cfg.sticker_fx || {})[side] || {};
    return { brightness: fx.brightness ?? 100, contrast: fx.contrast ?? 100, saturation: fx.saturation ?? 100, scale: fx.scale ?? 100 };
  },
  // brightness, contrast and saturation on the pixels themselves (no canvas filter: WebKitGTK on Linux may lack it);
  // alpha is left alone, so transparency stays
  adjust(cv, fx) {
    const br = fx.brightness / 100, c = fx.contrast / 100, sat = fx.saturation / 100;
    if (br === 1 && c === 1 && sat === 1) return cv.toDataURL("image/png");
    const out = document.createElement("canvas");
    out.width = cv.width; out.height = cv.height;
    const g = out.getContext("2d");
    g.drawImage(cv, 0, 0);
    const img = g.getImageData(0, 0, out.width, out.height), d = img.data;
    for (let i = 0; i < d.length; i += 4) {
      const r = d[i], gg = d[i + 1], b = d[i + 2], l = 0.299 * r + 0.587 * gg + 0.114 * b;
      d[i] = ((l + (r - l) * sat - 128) * c + 128) * br;      // Uint8ClampedArray rounds and clamps
      d[i + 1] = ((l + (gg - l) * sat - 128) * c + 128) * br;
      d[i + 2] = ((l + (b - l) * sat - 128) * c + 128) * br;
    }
    g.putImageData(img, 0, 0);
    return out.toDataURL("image/png");
  },
  // a slider let go: start again from the picture as picked, apply both values, send it to the tablet
  restyleSticker(side, fx) {
    api().sticker_source(side).then(url => {
      if (!url) return;
      const im = new Image();
      im.onload = () => {
        const cv = document.createElement("canvas");
        cv.width = im.naturalWidth || im.width; cv.height = im.naturalHeight || im.height;
        cv.getContext("2d").drawImage(im, 0, 0);
        api().set_sticker(side, this.adjust(cv, fx), null, fx).then(ok => { if (!ok) toast("Couldn't save the sticker"); refresh(); });
      };
      im.src = url;
    });
  },
  draw(ctx, f, lit) {
    const L = this.layout(), s = f.w / (this.rot(f) ? L.H : L.W);
    this.loadStickers();
    if (!lit) { ctx.fillStyle = "#fff"; ctx.fillRect(f.x, f.y, f.w, f.h); }
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    for (const b of L.boxes) {
      if (b.k === "sticker") { if (!lit) this.drawSticker(ctx, f, L, b); continue; }
      if (b.k === "light") continue;   // the tablet shows its light gauge only while a finger swipes there
      if (lit && !(b.k !== "pad" && lit.includes(b.n))) continue;
      if (b.k === "pbtn" && !lit) continue;   // drawn with the pad: one outline, as on the tablet
      // the pad's outline takes in its two buttons; a held button is a black block inside its half
      const whole = b.k === "pad" ? { ...b, h: b.h + this.PAD_BTN } : b;
      const [x, y, w, h] = this.box(f, L, whole), g = Math.max(1, (b.k === "pbtn" ? 16 : 5) * s);
      ctx.lineWidth = Math.max(1, 2.5 * s);
      ctx.strokeStyle = "#111"; ctx.fillStyle = lit ? "#111" : "#fff";
      roundRect(ctx, x + g, y + g, w - 2 * g, h - 2 * g, (b.k === "pad" ? 22 : 12) * s);
      if (b.k !== "bar") { ctx.fill(); ctx.stroke(); }
      if (b.k === "pad") {  // the line over the two buttons, and the one between them
        const line = (x0, y0, x1, y1) => {
          const [ax, ay] = this.toView(f, x0 / L.W, y0 / L.H), [bx, by] = this.toView(f, x1 / L.W, y1 / L.H);
          ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx, by); ctx.stroke();
        };
        line(b.x + 5, b.y + b.h, b.x + b.w - 5, b.y + b.h);
        line(b.x + b.w / 2, b.y + b.h, b.x + b.w / 2, b.y + b.h + this.PAD_BTN - 5);
      }
      if (!b.t) continue;
      ctx.save(); ctx.translate(x + w / 2, y + h / 2);
      if (this.rot(f)) ctx.rotate(Math.PI / 2);
      ctx.fillStyle = lit ? "#fff" : "#111";
      if (b.k === "top") {  // titles: up to three lines, smaller the more text there is (as on the tablet)
        const fl = fitLabel(b.t, b.w - 22, b.h - 18, b.w < 100 ? 25 : b.w < 120 ? 28 : 34, 15, "", C.mono), lh = fl.size * 1.2 * s;
        ctx.font = `${Math.max(5, fl.size * s)}px ${C.mono}`;
        fl.lines.forEach((l, i) => ctx.fillText(l, 0, (i - (fl.lines.length - 1) / 2) * lh, (b.w - 14) * s));
        ctx.restore(); continue;
      }
      ctx.font = `${Math.max(6, (b.k === "key" && b.t.length < 3 ? 44 : 28) * s)}px ${C.mono}`;
      ctx.fillText(b.t, 0, 0); ctx.restore();
    }
    ctx.textAlign = "start"; ctx.textBaseline = "alphabetic";
  },
};

// ---- handwriting (Hybrid > Handwriting): engine state, languages, the last words typed
const HW_WHY = { none: "No handwriting language installed", missing: "Handwriting engine missing from this copy",
  platform: "No handwriting engine on this system yet", starting: "Starting…" };
function renderHw() {
  const hw = S.hw || { why: "starting", langs: [] }, on = !!S.cfg.hw_enabled, ok = !hw.why && on;
  $("#hwState").textContent = on && hw.why ? HW_WHY[hw.why] || "Off" : "";
  $(".hwOff").hidden = !on || !hw.why;
  $("#hwAdd").hidden = hw.why !== "none" || S.os !== "windows";
  // experimental (Ted, 2026-12-07): everything under the switch is dimmed until it is on
  for (const el of $$("#hwPane [data-key]"))
    if (el.dataset.key !== "hw_enabled") el.closest(".opt, .range-row").classList.toggle("is-off", !ok);
  const sel = $("#hwLang"), want = ["", ...hw.langs].join("|");
  if (sel.dataset.have !== want) {
    sel.dataset.have = want;
    sel.innerHTML = "";
    for (const [v, t] of [["", "Windows default"], ...hw.langs.map(n => [n, n])]) {
      const o = document.createElement("option"); o.value = v; o.textContent = t; sel.appendChild(o);
    }
  }
  $("#hwPauseV").textContent = ((S.cfg.hw_pause_ms || 800) / 1000).toFixed(1) + " s";
  const st = hw.stats;
  $("#hwLast").textContent = on && st && st.words ? `${st.words} words written · last read in ${st.ms} ms` : "";
}
$("#hwAdd").addEventListener("click", () => api().hw_settings());

// the writing waiting to be typed, and the last words, on the touchpad of the Hybrid picture
function drawHw(ctx, f) {
  const hw = LIVE.hw;
  if (!hw || !Hybrid.on()) return;
  ctx.strokeStyle = "#111"; ctx.lineWidth = 2; ctx.lineCap = "round"; ctx.lineJoin = "round";
  for (const st of hw.ink || []) {
    ctx.beginPath();
    st.forEach(([fx, fy], i) => { const [x, y] = Hybrid.toView(f, fx, fy); if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y); });
    ctx.stroke();
  }
  const L = Hybrid.layout(), pad = L.boxes.find(b => b.k === "pad");
  if (hw.last && pad) {
    const [x, y] = Hybrid.toView(f, (pad.x + 24) / L.W, (pad.y + 40) / L.H);
    ctx.save(); ctx.translate(x, y); if (Hybrid.rot(f)) ctx.rotate(Math.PI / 2);
    ctx.fillStyle = C.area; ctx.font = `13px ${C.mono}`; ctx.fillText(hw.last, 0, 0); ctx.restore();
  }
}

const statics = {};
function drawTablet(cv) {
  if (!S || !cv.offsetParent) return;
  const [ctx, w, h] = fitCanvas(cv);
  ctx.clearRect(0, 0, w, h);
  const f = frameRect(w, h);
  roundRect(ctx, f.x - 14, f.y - 14, f.w + 28, f.h + 28, 14);
  ctx.fillStyle = C.body; ctx.fill();
  ctx.strokeStyle = C.frame; ctx.lineWidth = 1; ctx.stroke();
  ctx.fillStyle = C.screen; ctx.fillRect(f.x, f.y, f.w, f.h);
  if (Hybrid.on()) {  // the pen covers the whole tablet; the keyboard and touchpad are what the tablet shows
    Hybrid.draw(ctx, f);
    // the part of the glass the pen uses to reach the whole display (frame fractions, as it is held)
    const hu = S.used, band = hu && (hu[2] - hu[0] < 0.999 || hu[3] - hu[1] < 0.999);
    if (band) {
      const [bx0, by0] = Hybrid.toView(f, hu[0], hu[1]), [bx1, by1] = Hybrid.toView(f, hu[2], hu[3]);
      ctx.setLineDash([7, 4]); ctx.strokeStyle = C.area; ctx.lineWidth = 2;
      ctx.strokeRect(Math.min(bx0, bx1), Math.min(by0, by1), Math.abs(bx1 - bx0), Math.abs(by1 - by0));
      ctx.setLineDash([]);
    }
    tag(ctx, band ? "HYBRID: KEYBOARD + TOUCHPAD, PEN INSIDE THE BOX" : "HYBRID: KEYBOARD + TOUCHPAD, PEN EVERYWHERE",
        f.x + 6, f.y + f.h + 8, C.area);
    statics[cv.id] = ctx.getImageData(0, 0, cv.width, cv.height);
    return;
  }
  const u = S.used, cl = v => Math.min(1, Math.max(0, v));
  ctx.fillStyle = C.used;
  ctx.fillRect(f.x + cl(u[0]) * f.w, f.y + cl(u[1]) * f.h, (cl(u[2]) - cl(u[0])) * f.w, (cl(u[3]) - cl(u[1])) * f.h);
  ctx.strokeStyle = C.usedEdge; ctx.lineWidth = 1.5;
  ctx.strokeRect(f.x + cl(u[0]) * f.w, f.y + cl(u[1]) * f.h, (cl(u[2]) - cl(u[0])) * f.w, (cl(u[3]) - cl(u[1])) * f.h);
  const a = cv._drag || S.cfg.area;
  ctx.setLineDash([7, 4]); ctx.strokeStyle = C.area; ctx.lineWidth = 2;
  ctx.strokeRect(f.x + a[0] * f.w, f.y + a[1] * f.h, (a[2] - a[0]) * f.w, (a[3] - a[1]) * f.h);
  ctx.setLineDash([]);
  // the shapes: the active area's, and the display's (what the stretched area lands on)
  tag(ctx, "ACTIVE AREA " + ratioText(areaAspect(a)), f.x + a[0] * f.w + 6, f.y + a[1] * f.h + 6, C.area);
  const m = monitorNow();
  if (m && !cv._drag) {
    const d = ratioText(m.w / m.h);
    tag(ctx, S.cfg.fit === "stretch" ? "STRETCHED TO " + d : "DISPLAY " + d,
        f.x + cl(u[2]) * f.w - 6, f.y + cl(u[3]) * f.h - 6, C.usedEdge, true, true);
  }
  statics[cv.id] = ctx.getImageData(0, 0, cv.width, cv.height);
}

function drawStatic() {
  drawTablet($("#mapPreview"));
}

function drawLive() {
  if (view === "panel" && peTab !== "hybrid") { Duck.draw(); return; }
  for (const id of ["mapPreview", "scrPreview"]) {
    const cv = document.getElementById(id);
    if (!cv.offsetParent || !statics[id]) continue;
    const ctx = cv.getContext("2d");
    ctx.putImageData(statics[id], 0, 0);
    const p = LIVE.pen;
    const d = window.devicePixelRatio || 1, w = cv.width / d, h = cv.height / d;
    const f = id === "scrPreview" ? Scr.frame() : frameRect(w, h);
    if (!f) continue;
    if (Hybrid.on() && LIVE.keys && LIVE.keys.length) Hybrid.draw(ctx, f, LIVE.keys);
    drawHw(ctx, f);
    drawFingers(ctx, f);
    if (id === "scrPreview" && !(Hybrid.on() && Hybrid.turned())) Ink.draw(ctx, f);
    if (!p) continue;
    const [pp, pq] = Hybrid.on() ? Hybrid.fromView(f, p.p, p.q) : [p.p, p.q];
    const x = f.x + pp * f.w, y = f.y + pq * f.h;
    if (!p.touching && S.cfg.view_hover === false) continue;
    if (S.cfg.view_tilt !== false && p.tilt) {
      ctx.strokeStyle = "rgba(20,30,40,0.55)"; ctx.lineWidth = 2; ctx.lineCap = "round";
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + p.tilt[0] * 0.9, y + p.tilt[1] * 0.9); ctx.stroke();
    }
    const col = p.eraser ? C.eraser : (p.touching ? C.down : C.pen);
    const r = 5 + 11 * p.out / 1024;
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
    if (p.touching) { ctx.fillStyle = col; ctx.fill(); }
    ctx.strokeStyle = col; ctx.lineWidth = 2; ctx.stroke();
  }
  const p = LIVE.pen, g = gestureText();
  $("#homeReadout").innerHTML = g ? `<span><b>fingers</b> ${esc(g)}</span>` : p
    ? `<span><b>${p.eraser ? "eraser" : "pen"}</b> ${p.touching ? "down" : "hover"}</span><span><b>pressure</b> ${Math.round(p.out / 10.24)}%</span>` +
      `<span><b>tilt</b> ${p.tilt[0]}°, ${p.tilt[1]}°</span><span><b>display</b> ${p.screen[0]}, ${p.screen[1]}</span>`
    : "";
  if (view === "calibrate") {
    const max = S ? S.pressure_max : 4096, peak = LIVE.peak || 0;
    $("#peakBar").style.width = (100 * peak / max) + "%";
    $("#peakText").textContent = peak ? `Highest: ${Math.round(100 * peak / max)}% of the pen's range` : "Not pressed yet";
    if (p && p.touching) drawCurve(p.raw);
  }
}

// Fingers on the tablet: a ring per contact, grey when the pen or a palm has muted them.
function drawFingers(ctx, f) {
  const t = LIVE.touch;
  if (!t || !t.pts.length) return;
  ctx.lineWidth = 3;
  for (const [p, q] of t.pts) {
    const [x, y] = Hybrid.on() ? Hybrid.toView(f, p, q) : [f.x + p * f.w, f.y + q * f.h];
    ctx.beginPath(); ctx.arc(x, y, 13, 0, Math.PI * 2);
    ctx.strokeStyle = t.live ? C.area : C.grid;
    ctx.fillStyle = t.live ? "rgba(120,170,255,0.25)" : "rgba(128,128,128,0.2)";
    ctx.fill(); ctx.stroke();
  }
}
const GESTURES = { undo: "swipe: undo", redo: "swipe: redo", zoomin: "pinch: zoom in", zoomout: "pinch: zoom out",
  "pan begin": "pan", "pan end": "pan", "rotate begin": "twist: rotate", "rotate end": "twist: rotate",
  "profile next": "next profile", "profile prev": "previous profile", inkcleared: "swipe down: ink cleared" };
function gestureText() {
  const t = LIVE.touch, a = LIVE.gesture || "";
  const n = t ? t.pts.length : 0;
  let g = GESTURES[a] || (a.startsWith("tap ") ? `${a.split(" ")[1]}-finger tap ×${a.split(" ")[2]}` : a.startsWith("press ") ? "panel button" : "");
  if (t && n && !t.live) g = `${n} finger${n > 1 ? "s" : ""} muted (pen near or palm)`;
  else if (n && !g) g = `${n} finger${n > 1 ? "s" : ""} down` + (S.touch_mode === "windows" ? `, sent to ${OSDESK()} as touch` : S.touch_mode === "touchpad" ? ", touchpad" : "");
  if (t && t.palms) g += (g ? " · " : "") + `${t.palms} palm contact${t.palms > 1 ? "s" : ""} ignored`;
  return g;
}

// ------------------------------------------------------------------ Panel & gestures: fingers and a sample image

// A duck on the drawing area of the Panel & gestures picture acts out each gesture
// the tablet reports, as the PC passes it on: two fingers drag it, a pinch zooms it a step,
// five fingers turn it, three-finger swipes undo and redo its moves, five down puts it back.
// Fingers show as rings over the whole picture. Only the picture changes, never the tablet.
// The sample duck: "Small duck" from SVG Repo (svgrepo.com), the drawing as downloaded.
const DUCK_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="210" height="210" viewBox="0 0 209.322 209.322" fill="#000"><path d="M105.572,101.811c9.889-6.368,27.417-16.464,28.106-42.166c0.536-20.278-9.971-49.506-49.155-50.878 C53.041,7.659,39.9,28.251,36.071,46.739l-0.928-0.126c-1.932,0-3.438,1.28-5.34,2.889c-2.084,1.784-4.683,3.979-7.792,4.308 c-3.573,0.361-8.111-1.206-11.698-2.449c-4.193-1.431-6.624-2.047-8.265-0.759c-1.503,1.163-2.178,3.262-2.028,6.226 c0.331,6.326,4.971,18.917,16.016,25.778c7.67,4.765,16.248,5.482,20.681,5.482c0.006,0,0.006,0,0.006,0 c2.37,0,4.945-0.239,7.388-0.726c2.741,4.218,5.228,7.476,6.037,9.752c2.054,5.851-27.848,25.087-27.848,55.01 c0,29.916,22.013,48.475,56.727,48.475h55.004c30.593,0,70.814-29.908,75.291-92.48C180.781,132.191,167.028,98.15,105.572,101.811 z M18.941,77.945C8.775,71.617,4.992,58.922,5.294,55.525c0.897,0.24,2.194,0.689,3.228,1.042 c4.105,1.415,9.416,3.228,14.068,2.707c4.799-0.499,8.253-3.437,10.778-5.574c0.607-0.509,1.393-1.176,1.872-1.491 c0.87,0.315,0.962,0.693,1.176,3.14c0.196,2.26,0.473,5.37,2.362,9.006c1.437,2.761,3.581,5.705,5.646,8.542 c1.701,2.336,4.278,5.871,4.535,6.404c-0.445,1.184-4.907,3.282-12.229,3.282C30.177,82.591,23.69,80.904,18.941,77.945z M56.86,49.368c0-4.938,4.001-8.943,8.931-8.943c4.941,0,8.942,4.005,8.942,8.943c0,4.931-4.001,8.942-8.942,8.942 C60.854,58.311,56.86,54.299,56.86,49.368z M149.159,155.398l-20.63,11.169l13.408,9.293c0,0-49.854,15.813-72.198-6.885 c-11.006-11.16-13.06-28.533,4.124-38.84c17.184-10.312,84.609,3.943,84.609,3.943L134.295,147.8L149.159,155.398z"/></svg>`;
const Duck = {
  SIZE: 300, img: null, seen: -1, x: 0, y: 0, s: 1, r: 0, base: null, hist: [], fut: [], label: "", at: 0,
  load() {
    if (this.img) return;
    this.img = new Image();
    this.img.onload = () => this.draw();
    this.img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(DUCK_SVG);
  },
  state() { return { x: this.x, y: this.y, s: this.s, r: this.r }; },
  set(st) { Object.assign(this, st); },
  push() { this.hist.push(this.state()); if (this.hist.length > 50) this.hist.shift(); this.fut = []; },
  say(t) { this.label = t; this.at = performance.now(); },
  // new events since the last look; the first look on a page only notes where the list is
  feed(ev) {
    if (!ev) return;
    const prime = this.seen < 0;
    for (const [n, a] of ev) {
      if (n <= this.seen) continue;
      this.seen = n;
      if (!prime) this.act(a.split(" "));
    }
    if (prime && !ev.length) this.seen = 0;
  },
  act([name, a, b]) {
    if (name === "pan") {
      if (a === "begin") { this.push(); this.base = this.state(); this.say("Pan"); }
      else if (a === "end") this.base = null;
      else if (this.base) { this.x = this.base.x + (+a || 0); this.y = this.base.y + (+b || 0); this.at = performance.now(); }
    } else if (name === "rotate") {
      if (a === "begin") { this.push(); this.base = this.state(); this.say("Rotate"); }
      else if (a === "end") this.base = null;
      else if (this.base) { this.r = this.base.r + (+a || 0); this.say(`Rotate ${Math.round(+a || 0)}°`); }
    } else if (name === "zoomin" || name === "zoomout") {
      this.push();
      this.s = Math.max(0.25, Math.min(4, this.s * (name === "zoomin" ? 1.25 : 0.8)));
      this.say(name === "zoomin" ? "Zoom in" : "Zoom out");
    } else if (name === "undo") {
      if (this.hist.length) { this.fut.push(this.state()); this.set(this.hist.pop()); }
      this.say("Undo");
    } else if (name === "redo") {
      if (this.fut.length) { this.hist.push(this.state()); this.set(this.fut.pop()); }
      this.say("Redo");
    } else if (name === "tap") {
      const t = (S.taps || {})[`${a}x${b}`], what = t && t.keys ? (t.t || t.keys) : "not set";
      this.say(`${a}-finger tap ×${b}: ${what}`);
    } else if (name === "inkcleared") {
      this.hist = []; this.fut = []; this.set({ x: 0, y: 0, s: 1, r: 0 });
      this.say("Ink cleared");
    }
  },
  // what the caption says when no gesture is showing
  idle() {
    if (!S.connected) return "Connect the tablet to try the gestures";
    if (S.cfg.gestures === false && S.touch_mode === "shortcuts") return "Finger gestures are off";
    if (S.touch_mode === "windows") return `Fingers go to ${OSDESK()} as touch`;
    if (S.touch_mode === "touchpad") return "Fingers work as a touchpad";
    return "";
  },
  canvas(cls) {
    const wrap = $("#pmWrap");
    let cv = wrap && $("." + cls, wrap);
    if (wrap && !cv && $(".pm-ov", wrap)) {
      cv = document.createElement("canvas"); cv.className = cls;
      if (cls === "pm-duck") wrap.insertBefore(cv, $(".pm-ov", wrap)); else wrap.appendChild(cv);
    }
    return cv;
  },
  draw() {
    const g = Panel.geo;
    if (view !== "panel" || !g || !S) return;
    this.load();
    const under = this.canvas("pm-duck"), over = this.canvas("pm-fing");
    if (!under || !over || !under.offsetParent) return;
    const [ctx] = fitCanvas(under), [top] = fitCanvas(over), L = g.L, k = g.k;
    ctx.clearRect(0, 0, under.width, under.height); top.clearRect(0, 0, over.width, over.height);
    if (L.cal) return;
    // the duck, kept on the drawing area so it can't be lost off the edge
    const lim = (v, m) => Math.max(-m, Math.min(m, v));
    this.x = lim(this.x, L.paperW / 2); this.y = lim(this.y, L.VH / 2);
    ctx.save();
    ctx.translate(g.ox, g.oy); ctx.scale(k, k);
    ctx.beginPath(); ctx.rect(L.paperX, 0, L.paperW, L.VH); ctx.clip();
    if (this.img && this.img.complete && this.img.naturalWidth) {
      const d = this.SIZE * this.s;
      ctx.save();
      ctx.translate(L.paperX + L.paperW / 2 + this.x, L.VH / 2 + this.y); ctx.rotate(this.r * Math.PI / 180);
      ctx.drawImage(this.img, -d / 2, -d / 2, d, d);
      ctx.restore();
    }
    // the caption: the last gesture for a moment, else why nothing will happen
    const age = performance.now() - this.at, live = this.label && age < 1500;
    const text = live ? this.label : this.idle();
    if (text) {
      ctx.globalAlpha = live ? Math.min(1, (1500 - age) / 400) : 0.6;
      ctx.font = `bold 40px ${Scr.F}`;
      const w = Math.min(L.paperW - 40, ctx.measureText(text).width + 56), cx = L.paperX + L.paperW / 2;
      ctx.fillStyle = "#000"; roundRect(ctx, cx - w / 2, L.VH - 130, w, 80, 18); ctx.fill();
      ctx.fillStyle = "#fff"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(text, cx, L.VH - 90, w - 40);
      ctx.textAlign = "start"; ctx.textBaseline = "alphabetic"; ctx.globalAlpha = 1;
    }
    ctx.restore();
    drawFingers(top, { x: g.ox, y: g.oy, w: L.VW * k, h: L.VH * k });
  },
};

// ------------------------------------------------------------------ pen mask on the Home picture

// Where the mask comes from: the image it was made from (kept on the PC with where it sits, like
// the tracing image, so moving and zooming stays sharp after a restart too) or, for a mask made
// before images were kept (or cleared), the stored cells themselves. s = zoom, ox / oy = offset as
// a fraction of the screen. The cells are rendered from it; the tablet gets them when a drag or
// zoom ends. Levels are 0 (open) .. 255 (pen ignored), MASK_N x MASK_N cells over the screen as it sits.
let MASK_N = 720;
let maskSrc = null, maskLoading = "";
function gridCanvas(lv) {
  const c = document.createElement("canvas"); c.width = c.height = MASK_N;
  const g = c.getContext("2d"), d = g.createImageData(MASK_N, MASK_N);
  for (let i = 0; i < lv.length; i++) { const v = 255 - lv[i]; d.data[4 * i] = d.data[4 * i + 1] = d.data[4 * i + 2] = v; d.data[4 * i + 3] = 255; }
  g.putImageData(d, 0, 0);
  return c;
}
const maskWant = () => `${S.cfg.mask_active}:${S.mask_ver}`;
async function maskLoad(want) {  // the active mask from the PC: its image if it has one, else its cells
  maskLoading = want;
  const id = S.cfg.mask_active, entry = (S.cfg.masks || []).find(m => m.id === id);
  if (entry && entry.src) {
    const m = await api().mask_source();
    if (m && maskLoading === want) {
      const img = new Image();
      img.onload = () => {
        if (maskLoading !== want) return;
        maskSrc = { el: img, grid: false, s: m.s, ox: m.ox, oy: m.oy, ver: S.mask_ver, id };
        maskOverlays = {}; Scr.draw();
      };
      img.src = m.url;
      return;
    }
  }
  const m = await api().get_mask();
  if (!m || maskLoading !== want) return;  // stale
  MASK_N = m.n;
  const bin = atob(m.b64), lv = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) lv[i] = bin.charCodeAt(i);
  maskSrc = { el: gridCanvas(lv), grid: true, s: 1, ox: 0, oy: 0, ver: m.ver, lv, id };
  maskOverlays = {};
  Scr.draw();
}
function maskSource() {
  if (!S || !S.cfg.mask_active) return null;
  const committing = maskSrc && maskSrc.ver === null;
  const want = maskWant();
  if (!committing && (!maskSrc || maskSrc.id !== S.cfg.mask_active || maskSrc.ver !== S.mask_ver) && maskLoading !== want && S.mask_ver !== undefined)
    maskLoad(want);
  return maskSrc && maskSrc.id === S.cfg.mask_active ? maskSrc : null;
}
// The source drawn into the grid (white outside it): levels 0..255.
function maskRender(src) {
  const N = MASK_N, c = document.createElement("canvas");
  c.width = c.height = N;
  const g = c.getContext("2d", { willReadFrequently: true });
  g.fillStyle = "#fff"; g.fillRect(0, 0, N, N);
  g.imageSmoothingEnabled = !src.grid;
  const r = maskRect(src, N, N);
  g.drawImage(src.el, r.x, r.y, r.w, r.h);
  const px = g.getImageData(0, 0, N, N).data, out = new Uint8Array(N * N);
  for (let i = 0; i < N * N; i++)
    out[i] = Math.round(255 - (0.2126 * px[4 * i] + 0.7152 * px[4 * i + 1] + 0.0722 * px[4 * i + 2]));
  return out;
}
// Where the source sits on a W x H picture of the screen: the image covers the screen at zoom 1.
function maskRect(src, W, H) {
  const [vw, vh] = S.view || [1, 1];
  let dw = W, dh = H;
  if (!src.grid) {
    const k = Math.max(vw / src.el.width, vh / src.el.height);
    dw = src.el.width * k * W / vw; dh = src.el.height * k * H / vh;
  }
  dw *= src.s; dh *= src.s;
  return { x: (W - dw) / 2 + src.ox * W, y: (H - dh) / 2 + src.oy * H, w: dw, h: dh };
}
let maskOverlays = {};  // by opacity, {key, canvas}: the shaded picture, redrawn only when something changes
// Black whose alpha is the level after contrast and invert (penmask.contrast_table), times a:
// what the tablet lays over its screen at a = 0.4.
// a = how dark a spot the pen can't reach at all is drawn. Intensity scales the shades as it scales
// the hold on the pen (core.mask_pressure: min(1, intensity x shade)), so 0% shows nothing.
function maskLayer(a) {
  const src = maskSource();
  if (!src) return null;
  const k = S.cfg.mask_contrast || 1, inv = !!S.cfg.mask_invert, str = S.cfg.mask_strength ?? 1;
  const key = [src.ver, src.s, src.ox, src.oy, k, inv, str, src.el.width].join();
  let o = maskOverlays[a];
  if (!o || o.key !== key) {
    const lv = src.grid && src.s === 1 && !src.ox && !src.oy ? src.lv : maskRender(src);
    const c = document.createElement("canvas"); c.width = c.height = MASK_N;
    const g = c.getContext("2d"), d = g.createImageData(MASK_N, MASK_N);
    for (let i = 0; i < lv.length; i++)
      d.data[4 * i + 3] = Math.round(a * Math.min(255, str * Math.max(0, Math.min(255, Math.floor(128 + ((inv ? 255 - lv[i] : lv[i]) - 127.5) * k)))));
    g.putImageData(d, 0, 0);
    o = maskOverlays[a] = { key, canvas: c };
  }
  return o.canvas;
}
async function maskCommit(src = maskSource()) {
  if (!src) return;
  const lv = maskRender(src);
  let bin = "";
  for (let i = 0; i < lv.length; i += 0x8000) bin += String.fromCharCode.apply(null, lv.subarray(i, i + 0x8000));
  const ver = await api().set_mask(btoa(bin), src.grid ? null : { s: src.s, ox: src.ox, oy: src.oy });
  src.ver = ver; S.mask_ver = ver; maskLoading = `${src.id}:${ver}`;  // the source (and its zoom / offset) stays
  if (src.grid) { src.lv = lv; }
  S.cfg.mask_on = true;
  refresh();
}
$("#dragHint").textContent = "Drag a box to use part of the tablet";

// drag on Calibrate's screen area picture: the active area
(() => {
  const cv = $("#mapPreview");
  let start = null;
  const frac = (e, clamp = true) => {
    const r = cv.getBoundingClientRect(), f = frameRect(r.width, r.height);
    const p = (e.clientX - r.left - f.x) / f.w, q = (e.clientY - r.top - f.y) / f.h;
    return clamp ? [Math.min(1, Math.max(0, p)), Math.min(1, Math.max(0, q))] : [p, q];
  };
  const box = (a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
  const onScreen = e => { const [p, q] = frac(e, false); return p >= 0 && p <= 1 && q >= 0 && q <= 1; };
  cv.addEventListener("mousemove", e => {
    if (!start) cv.style.cursor = onScreen(e) ? "crosshair" : "default";
  });
  cv.addEventListener("mousedown", e => {
    if (onScreen(e)) start = frac(e);  // only the screen itself, not the frame or the space beside it
  });
  window.addEventListener("mousemove", e => {
    if (!start) return;
    cv._drag = box(start, frac(e));
    drawTablet(cv);
  });
  window.addEventListener("mouseup", e => {
    if (!start) return;
    const a = box(start, frac(e));
    start = null; cv._drag = null;
    if (a[2] - a[0] >= 0.05 && a[3] - a[1] >= 0.05) setArea(a); else drawTablet(cv);
  });
})();
window.addEventListener("resize", () => { drawStatic(); Scr.draw(); if (view === "panel" && S) Panel.draw(); });

// ------------------------------------------------------------------ pressure curve

function pressureOut(raw) {
  const max = S ? S.pressure_max : 4096, th = +S.cfg.threshold, g = +S.cfg.gamma;
  let n = raw / max;
  if (n <= th) return 0;
  n = (n - th) / (1 - th);
  return Math.max(1, Math.min(1024, Math.round(1024 * Math.pow(n, g))));
}

function drawCurve(marker) {
  const cv = $("#curve");
  if (!S || !cv.offsetParent) return;
  const [ctx, w, h] = fitCanvas(cv);
  const pad = 26, W = w - 2 * pad, H = h - 2 * pad, max = S.pressure_max;
  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = C.grid; ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    ctx.beginPath(); ctx.moveTo(pad, pad + H * i / 4); ctx.lineTo(pad + W, pad + H * i / 4); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(pad + W * i / 4, pad); ctx.lineTo(pad + W * i / 4, pad + H); ctx.stroke();
  }
  ctx.setLineDash([3, 4]); ctx.strokeStyle = C.text; ctx.globalAlpha = 0.45;
  ctx.beginPath(); ctx.moveTo(pad, pad + H); ctx.lineTo(pad + W, pad); ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
  const grad = ctx.createLinearGradient(pad, 0, pad + W, 0);
  grad.addColorStop(0, C.pen); grad.addColorStop(1, C.area);
  ctx.strokeStyle = grad; ctx.lineWidth = 2.5; ctx.beginPath();
  for (let i = 0; i <= 200; i++) {
    const raw = max * i / 200, x = pad + W * i / 200, y = pad + H - H * pressureOut(raw) / 1024;
    i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
  }
  ctx.stroke();
  ctx.fillStyle = C.text; ctx.font = "10px 'IBM Plex Mono'";
  ctx.fillText("PEN PRESSURE →", pad, h - 7);
  ctx.save(); ctx.translate(11, pad + H); ctx.rotate(-Math.PI / 2); ctx.fillText("SENT TO APPS →", 0, 0); ctx.restore();
  if (marker != null) {
    const x = pad + W * marker / max, y = pad + H - H * pressureOut(marker) / 1024;
    ctx.fillStyle = C.marker; ctx.beginPath(); ctx.arc(x, y, 4.5, 0, Math.PI * 2); ctx.fill();
  }
}

// ------------------------------------------------------------------ calibration

// How the tablet lies on the desk. The picture is the tablet in portrait (power button on the top
// edge and USB-C cable on the bottom edge, both near the left), turned the way it sits.
const DESK = [
  { key: "landscape-left-up", name: "Landscape, left side up", sub: "Cable on the left, near the top", turn: 90, tag: "most common" },
  { key: "landscape-right-up", name: "Landscape, right side up", sub: "Cable on the right, near the bottom", turn: -90 },
  { key: "portrait", name: "Portrait", sub: "Cable at the bottom, left", turn: 0 },
  { key: "portrait-flipped", name: "Upside down", sub: "Cable at the top, right", turn: 180 },
];
function deskSvg(turn) {
  return `<svg viewBox="0 0 110 96" fill="none" stroke-linecap="round"><g transform="rotate(${turn} 55 48)">
    <rect x="32" y="15" width="46" height="62" rx="4" fill="#0f1d2c" style="stroke:var(--accent)" stroke-width="1.4"/>
    <rect x="37.5" y="20.5" width="35" height="51" fill="#e9e6dc" opacity=".9"/>
    <rect x="37" y="10.5" width="11" height="4" rx="1.2" style="fill:var(--accent2)"/>
    <rect x="39.5" y="77" width="6" height="5" rx="1" style="fill:var(--dim)"/><path d="M42.5 82c0 5 3 6 3 12" style="stroke:var(--dim)" stroke-width="1.8"/>
  </g></svg>`;
}
function renderPositions(box) {
  if (!box || !S) return;
  const busy = !!S.calibrating;
  box.innerHTML = DESK.map(d => `<button class="pos ${S.position === d.key ? "on" : ""}" data-pos="${d.key}" ${busy ? "disabled" : ""}>
    ${deskSvg(d.turn)}<div>${d.name}</div><div class="sub">${d.sub}${d.tag ? ` · <span class="tag">${d.tag}</span>` : ""}</div></button>`).join("");
  for (const b of $$(".pos", box)) b.onclick = () => {
    if (S.calibrating) return;
    S.position = b.dataset.pos;
    for (const x of $$(".pos", box)) x.classList.toggle("on", x === b);
    api().set_position(b.dataset.pos).then(refresh);
  };
}
function positionWarning() {
  return S && S.position_mismatch ? `<div class="note warn mt"><svg><use href="#i-warn"/></svg><div>Your saved calibration was made with the tablet lying a different way. Calibrate again so the cursor follows the pen.</div></div>` : "";
}

const TARGET_NAMES = ["top left", "top middle", "top right", "middle left", "centre", "middle right",
                      "bottom left", "bottom middle", "bottom right"];
const GRID = [[.1, .1], [.5, .1], [.9, .1], [.1, .5], [.5, .5], [.9, .5], [.1, .9], [.5, .9], [.9, .9]];
function targetsFor(mode) {
  if (mode === "sheet4") return [1, 3, 9, 7].map(n => ({ n, uv: GRID[n - 1] }));
  if (mode === "corners") return [[0, 0], [1, 0], [1, 1], [0, 1]].map((uv, i) => ({ n: i + 1, uv }));
  return GRID.map((uv, i) => ({ n: i + 1, uv }));
}

for (const b of $$("#calModes .mode")) {
  b.onclick = () => {
    if (S && S.calibrating) return;
    calMode = b.dataset.mode;
    for (const x of $$("#calModes .mode")) x.classList.toggle("on", x === b);
    renderCalibration();
  };
}
$("#calStart").onclick = () => {
  if (!S.connected) { toast("Connect the tablet first"); return; }
  if (!S.position) { toast("First pick how your tablet is lying"); return; }
  Cal.seen = null;  // the result of this run shows when it's done
  api().start_calibration(calMode);
};

// ------------------------------------------------------------------ calibration window

// Calibrating, one step at a time, over the rest of the app: opened from Calibrate, from Home's
// banner, and as a step of the setup guide. The steps' contents are rendered by renderCalibration.
const Cal = {
  isOpen: false,
  step: 0,
  seen: null,  // the result already there when the window opened, so it isn't shown as new
  steps: ["Desk position", "Targets", "Tap the targets"],
  open(step = 0) {
    this.isOpen = true;
    this.step = step;
    this.seen = S ? JSON.stringify(S.cal_result) : null;
    $("#calwin").classList.add("on");
    if (S) renderCalibration();
    this.render();
  },
  close() {
    if (S && S.calibrating) api().cancel_calibration();
    this.isOpen = false;
    $("#calwin").classList.remove("on");
    if (Wizard.isOpen) { Wizard._rendered = null; Wizard.render(); }
  },
  canNext() {
    if (!S) return false;
    if (this.step === 0) return !!S.position;
    if (this.step === 2) return !S.calibrating;
    return true;
  },
  render() {
    if (!this.isOpen) return;
    $("#cwSide").innerHTML = `<div class="lbl">Calibration</div>` + this.steps.map((t, i) =>
      `<div class="wz-step ${i === this.step ? "on" : i < this.step ? "done" : ""}"><span class="n">${i < this.step ? "✓" : i + 1}</span>${t}</div>`).join("");
    for (const el of $$("#calwin .cw-step")) el.hidden = +el.dataset.step !== this.step;
    const last = this.step === this.steps.length - 1, c = S && S.calibrating;
    const done = S && S.cal_result && S.cal_result.ok && JSON.stringify(S.cal_result) !== this.seen;
    $("#cwBack").style.visibility = this.step && !c ? "visible" : "hidden";
    $("#cwNext").textContent = !last ? "Continue" : done ? "Done" : "Close";
    $("#cwNext").classList.toggle("acc", !last || !!done);  // Start calibration is the main button until then
    $("#cwNext").disabled = !this.canNext();
    $("#cwClose").style.display = last ? "none" : "";
  },
};
$("#cwNext").onclick = () => {
  if (!Cal.canNext()) return;
  if (Cal.step === Cal.steps.length - 1) { Cal.close(); return; }
  Cal.step++;
  Cal.render();
};
$("#cwBack").onclick = () => { if (Cal.step && !(S && S.calibrating)) { Cal.step--; Cal.render(); } };
$("#cwClose").onclick = () => Cal.close();
$("#calCancel").onclick = () => api().cancel_calibration();

function renderCalibration() {
  if (!S) return;
  const c = S.calibrating, mode = c ? c.mode : calMode;
  const tg = targetsFor(mode), done = c ? c.index : -1;
  renderPositions($("#calPositions"));
  $("#posWarn").innerHTML = positionWarning();
  const tall = S.position === "portrait" || S.position === "portrait-flipped";
  const svg = $("#calSvg"), W = tall ? 190 : 340, H = tall ? 254 : 255, x0 = (400 - W) / 2, y0 = 22;
  let out = `<rect x="${x0 - 12}" y="${y0 - 12}" width="${W + 24}" height="${H + 24}" rx="12" fill="#0f1d2c" style="stroke:var(--accent-b)"/>` +
            `<rect x="${x0}" y="${y0}" width="${W}" height="${H}" fill="#e9e6dc"/>`;
  tg.forEach((t, i) => {
    const x = x0 + t.uv[0] * W, y = y0 + t.uv[1] * H;
    const state = !c ? "idle" : i < done ? "done" : i === done ? "next" : "todo";
    const col = state === "done" ? "#2f9e6a" : state === "next" ? "#c0392b" : "#2a3a4c";
    if (state === "next") out += `<circle cx="${x}" cy="${y}" r="17" fill="none" stroke="${col}" stroke-width="2.5"><animate attributeName="r" values="14;19;14" dur="1.2s" repeatCount="indefinite"/></circle>`;
    if (state === "done") out += `<circle cx="${x}" cy="${y}" r="9" fill="${col}"/>`;
    else out += `<path d="M${x - 11} ${y}h22M${x} ${y - 11}v22" stroke="${col}" stroke-width="1.6"/><rect x="${x - 4.5}" y="${y - 4.5}" width="9" height="9" fill="none" stroke="${col}"/>`;
    const tx = t.uv[0] > .7 ? x - 20 : x + 10, ty = t.uv[1] > .7 ? y - 12 : y + 22;
    out += `<text x="${tx}" y="${ty}" font-family="IBM Plex Mono" font-size="12" fill="${col}">${t.n}</text>`;
  });
  svg.innerHTML = out;
  $("#calPrompt").textContent = c ? c.prompt : (S.connected ? "Ready when you are." : "Connect the tablet to calibrate.");
  $("#calBar").style.width = c ? (100 * c.index / c.total) + "%" : "0";
  $("#calStart").style.display = c ? "none" : "";
  $("#calStart").disabled = !S.connected;
  $("#calCancel").style.display = c ? "" : "none";
  const r = S.cal_result, fresh = r && JSON.stringify(r) !== Cal.seen;  // not one from an earlier session
  $("#calResult").innerHTML = fresh && !c ? `<div class="note ${r.ok ? "ok" : "warn"}"><svg><use href="#i-${r.ok ? "check" : "warn"}"/></svg><div>${esc(r.text)}</div></div>` : "";
  const k = S.calibration;
  $("#calOpen").textContent = k ? "Recalibrate" : "Calibrate";
  $("#calPageWarn").innerHTML = positionWarning();
  if (!k) {
    $("#calSaved").textContent = "Not calibrated yet";
    $("#calSaved").dataset.tip = S.position ? "Until then the cursor uses the desk position you picked and the whole tablet." : "Three short steps.";
  } else delete $("#calSaved").dataset.tip;
  if (!k) return;
  else {
    let html = "";
    const res = k.residual_mm || [];
    if (res.length === 9) {
      // a square per target, coloured by how far its tap was from a perfect fit (already corrected for)
      const avg = res.reduce((a, b) => a + b, 0) / res.length;
      html += `<div class="cal-map" aria-label="Accuracy at each target">` + res.map((v, i) =>
        `<i class="${v < 0.8 ? "good" : v < 2 ? "mid" : "bad"}" data-tip="${TARGET_NAMES[i]}: ${v.toFixed(2)} mm"></i>`).join("") + "</div>" +
        `<span class="cal-stats" data-tip="Tap error after correction: average / worst">${avg.toFixed(2)} / ${Math.max(...res).toFixed(2)} mm</span>`;
    }
    // one row: accuracy map, error, then what was saved (the date on hover)
    html += `<span class="cal-sum" data-tip="Saved ${esc(k.date || "")}">${k.points}-pt · ${k.landscape ? "landscape" : "portrait"}</span>`;
    $("#calSaved").innerHTML = html;
  }
}

const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// ------------------------------------------------------------------ setup guide

const Wizard = {
  isOpen: false,
  step: 0,
  backedUp: false,
  devOn: false,
  keyOk: false,
  busy: false,
  msg: null,
  steps: ["Welcome", "Back up", "Developer mode", "Plug in", "Pair this computer", "Calibrate", "Wi-Fi", "Done"],
  wifiBusy: false,
  wifiMsg: null,

  MODELS: [["ferrari", "Paper Pro"], ["chiappa", "Paper Pro Move"], ["rm2", "reMarkable 2"], ["rm1", "reMarkable 1"]],
  // The Paper Pro and the Move need developer mode (and the reset and backup it brings); the
  // rM1 / rM2 answer on the cable as they are.
  devMode() { return !S || !S.cfg.model || S.cfg.model === "ferrari" || S.cfg.model === "chiappa"; },
  // SSH answering on the cable means developer mode is already on (the Paper Pro and the Move only
  // serve SSH there in developer mode): the backup and reset steps don't apply.
  devAlready() { return this.devMode() && !!S && !!S.ssh; },
  skipDev(step) { return (step === 1 || step === 2) && (!this.devMode() || this.devAlready()); },
  beta() { return !!S && !!S.cfg.model && S.cfg.model !== "ferrari" && S.cfg.model !== "chiappa"; },  // the Move has its own tester
  open() { this.isOpen = true; this.step = 0; this.msg = null; $("#wizard").classList.add("on"); this.render(); },
  close() { this.isOpen = false; $("#wizard").classList.remove("on"); },

  canNext() {
    switch (this.step) {
      case 1: return this.backedUp || !this.devMode() || this.devAlready();
      case 2: return this.devOn || !this.devMode() || this.devAlready();
      case 3: return S && S.ssh;
      case 4: return this.keyOk || (S && S.connected);
      default: return true;
    }
  },

  // re-draw the body only when something it shows has changed, so clicks aren't lost mid-redraw
  sig() {
    const v = !S ? null : this.step === 0 ? [S.cfg.model, this.devAlready()]
      : this.step === 1 || this.step === 2 ? this.devAlready() : this.step === 3 ? [S.link, S.ssh]
      : this.step === 5 ? [S.connected, !!S.calibrating, !!S.calibration, S.calibration && S.calibration.date, Cal.isOpen]
      : this.step === 6 ? [S.cfg.wifi, S.cfg.wifi_host, S.connected, this.wifiBusy, this.wifiMsg] : null;
    return JSON.stringify([this.step, v]);
  },

  render() {
    const side = $("#wzSide");
    side.innerHTML = `<div class="lbl">Setup guide</div>` + this.steps.map((t, i) => {
      const done = i < this.step || (this.devAlready() && (i === 1 || i === 2));
      return `<div class="wz-step ${i === this.step ? "on" : done ? "done" : ""}"><span class="n">${done ? "✓" : i || "·"}</span>${t}</div>`; }).join("");
    const sig = this.sig();
    if (!this._rendered || this._rendered !== sig) {
      const keep = $("#wzPw") && $("#wzPw").value;
      $("#wzBody").innerHTML = this.body();
      if (keep && $("#wzPw")) $("#wzPw").value = keep;
      this.wire();
      this._rendered = sig;
    }
    $("#wzBack").style.visibility = this.step ? "visible" : "hidden";
    const last = this.step === this.steps.length - 1;
    $("#wzNext").textContent = last ? "Start drawing" : "Continue";
    $("#wzNext").disabled = !this.canNext();
    $("#wzSkip").style.display = last ? "none" : "";
  },

  body() {
    const S_ = S || { link: false, ssh: false, cfg: {} };
    switch (this.step) {
      case 0: return `
        <div class="lbl">Welcome</div><h1 class="mt">Turn your reMarkable into a drawing tablet</h1>
        <p class="lead">Your reMarkable becomes a pen tablet for ${LINUX() ? "Linux" : "Windows"}, with pressure, tilt and the eraser end, and it shows what you draw on its own screen. This guide takes about ${this.devMode() && !this.devAlready() ? 15 : 5} minutes, once.</p>
        ${this.devAlready() ? `<div class="note ok mt"><svg><use href="#i-check"/></svg><div>Developer mode is already on. Backup and reset are skipped.</div></div>` : ""}
        <div class="illus"><svg viewBox="0 0 300 140" fill="none" stroke-linecap="round" stroke-linejoin="round">
          <rect x="8" y="30" width="120" height="86" rx="7" style="stroke:var(--accent)" stroke-width="1.5"/><rect x="18" y="38" width="100" height="70" style="fill:var(--accent-d)"/>
          <path d="M30 92c14-26 24-26 32-10s18 16 32-14" style="stroke:var(--text)" stroke-width="2"/>
          <path d="M136 73h40" style="stroke:var(--accent2)" stroke-width="1.5" stroke-dasharray="4 4"/>
          <rect x="184" y="20" width="108" height="72" rx="4" style="stroke:var(--accent2)" stroke-width="1.5"/><path d="M226 92v14M212 108h30" style="stroke:var(--accent2)" stroke-width="1.5"/>
          <path d="M200 68c14-26 24-26 32-10s18 16 32-14" style="stroke:var(--accent2)" stroke-width="2"/></svg></div>
        <div class="pane-title mt">Which tablet?</div>
        <div class="seg mt" id="wzModel">${this.MODELS.map(([k, n]) => `<button data-v="${k}" class="${(S_.cfg.model || "ferrari") === k ? "on" : ""}">${n}</button>`).join("")}</div>
        ${!this.beta() ? "" : `<p class="hint mt">Support for the ${this.MODELS.find(m => m[0] === S_.cfg.model)[1]} is new and not yet tested on one. If something is off, the pen's direction or the tablet screen, please report it.</p>`}
        <div class="pane-title mt">You'll need</div>
        <ol class="steps"><li><div>The tablet, charged, and its USB cable</div></li>${this.devMode() && !this.devAlready() ? "<li><div>Your reMarkable account, for the backup</div></li>" : ""}<li><div>About ${this.devMode() && !this.devAlready() ? 15 : 5} minutes</div></li></ol>`;
      case 1: return `
        <div class="lbl">Step 1 · Back up</div><h1 class="mt">Make sure your notebooks are in the cloud</h1>
        ${this.devAlready() ? `<div class="note ok mt"><svg><use href="#i-check"/></svg><div>Developer mode is already on. No reset, so nothing to back up.</div></div>` : ""}
        ${this.devAlready() ? "" : `<p class="hint">Already in developer mode? Plug the tablet in and this step is skipped.</p>`}
        <p class="lead">Turning on developer mode resets the tablet and <b>erases everything on it</b>. Your notebooks come back from the reMarkable cloud when you sign in again.</p>
        <ol class="steps">
          <li><div>On the tablet, connect to Wi-Fi and check it's signed in to your reMarkable account with sync on.</div></li>
          <li><div>Wait for it to finish syncing.</div></li>
          <li><div>Open the <b>reMarkable app</b> on your phone or computer and check your notebooks and files are all there.</div></li>
        </ol>
        <div class="note mt"><svg><use href="#i-info"/></svg><div><b>No Connect subscription?</b> Without one, the cloud only keeps files you've used in the last 50 days (<a onclick="api().open_url('https://support.remarkable.com/articles/Knowledge/Using-reMarkable-without-a-subscription')">reMarkable's page</a>). Before resetting, either open each older notebook once so it syncs, or start the free Connect trial if your account still has it. As a last resort, send notebooks to Google Drive or download them through the reMarkable app. Those copies come back as PDFs, not editable notebooks.</div></div>
        <label class="check"><input type="checkbox" id="wzBackup" ${this.backedUp ? "checked" : ""}><div>My notebooks show up in the reMarkable app. I understand the tablet will be erased and restored from the cloud.</div></label>`;
      case 2: return `
        <div class="lbl">Step 2 · Developer mode</div><h1 class="mt">Turn on developer mode</h1>
        ${this.devAlready() ? `<div class="note ok mt"><svg><use href="#i-check"/></svg><div>Developer mode is already on. Nothing to do here.</div></div>` : ""}
        <p class="lead">This is reMarkable's official switch that lets a computer talk to the tablet over the cable. On the tablet:</p>
        <ol class="steps">
          <li><div>Open <b>Settings</b>, then go to<div class="path">Software › Advanced › Developer mode</div></div></li>
          <li><div>Confirm. The tablet resets itself and restarts.</div></li>
          <li><div>Go through the tablet's setup again and sign in to your account. Your notebooks download from the cloud.</div></li>
        </ol>
        <div class="note warn mt"><svg><use href="#i-warn"/></svg><div>From now on the tablet shows a developer-mode warning at every start. That's normal. reMarkable notes that developer mode weakens the tablet's security and isn't covered by the warranty; turning it off later needs their recovery tool. <a onclick="api().open_url('https://developer.remarkable.com/documentation/developer-mode')">Read reMarkable's page</a></div></div>
        <label class="check"><input type="checkbox" id="wzDev" ${this.devOn ? "checked" : ""}><div>Developer mode is on and the tablet is set up again.</div></label>`;
      case 3: return `
        <div class="lbl">Step 3 · Plug in</div><h1 class="mt">Connect the cable</h1>
        <p class="lead">Plug the tablet into this computer with the USB-C cable and unlock it. This page checks for it by itself.</p>
        <div class="live">
          <div class="row ${S_.link ? "ok" : ""}"><span class="dot ${S_.link ? "ok" : "busy"}"></span><div>${S_.link ? "Tablet found on the cable" : "Looking for the tablet…"}</div></div>
          <div class="row ${S_.ssh ? "ok" : ""}"><span class="dot ${S_.ssh ? "ok" : S_.link ? "warn" : ""}"></span><div>${S_.ssh ? "The tablet is answering" : S_.link ? (this.devMode() ? "The tablet is there, but developer mode isn't answering yet" : "The tablet is there, but isn't answering yet") : "Waiting for the tablet"}</div></div>
        </div>
        <div class="pane-title mt2">Not working?</div>
        <ol class="steps">
          <li><div>Wake and unlock the tablet. It disconnects while asleep.</div></li>
          <li><div>Unplug the cable, wait five seconds, plug it back in. ${LINUX() ? "The USB network sometimes needs a second try. Still nothing: see linux/README-linux.md." : "Windows sometimes needs a second try."}</div></li>
          <li><div>Try another USB port or cable. Some cables only charge.</div></li>
        </ol>`;
      case 4: return `
        <div class="lbl">Step 4 · Pair this computer</div><h1 class="mt">Enter the tablet's password, once</h1>
        <p class="lead">The tablet shows a password for developer access. You type it here one time; the app uses it to set up a private key so it never needs it again. The password itself is not saved.</p>
        <ol class="steps"><li><div>On the tablet, open<div class="path">Settings › General › Help › About › Copyrights and licenses</div><div class="sub">The password is under "General information". It's case-sensitive.</div></div></li></ol>
        <div class="row mt2" style="max-width:520px"><input class="input mono" type="password" id="wzPw" placeholder="tablet password" autocomplete="off" spellcheck="false">
          <button class="btn blue" id="wzPair" ${this.busy ? "disabled" : ""}>${this.busy ? "Pairing…" : "Pair"}</button></div>
        <div class="mt" id="wzMsg">${this.msg ? `<div class="note ${this.msg.ok ? "ok" : "warn"}"><svg><use href="#i-${this.msg.ok ? "check" : "warn"}"/></svg><div>${esc(this.msg.text)}</div></div>` : ""}</div>`;
      case 5: {
        const k = S && S.calibration;
        return `
        <div class="lbl">Step 5 · Calibrate (optional)</div><h1 class="mt">Show the app where your pen lands</h1>
        <p class="lead">The pen works without it. Calibrate only if the cursor lands off the pen tip.</p>
        ${k ? `<div class="note ok mt"><svg><use href="#i-check"/></svg><div>Calibrated: ${k.points} points, tablet ${k.landscape ? "landscape" : "portrait"}.</div></div>` : ""}
        <div class="row mt2"><button class="btn lg" id="wzCal" ${!S || !S.connected ? "disabled" : ""}>${S && S.connected ? (k ? "Calibrate again" : "Calibrate") : "Connecting…"}</button></div>
        <p class="hint mt" data-tip="The tablet's own mapping is used until then. Calibrating fixes small edge offsets and how the tablet sits.">You can do this later from Calibrate.</p>`;
      }
      case 6: {
        const on = !!S_.cfg.wifi, m = this.wifiMsg;
        return `
        <div class="lbl">Step 6 · Wi-Fi (optional)</div><h1 class="mt">Use it without the cable too</h1>
        <p class="lead">With the cable plugged in, the app can switch on reMarkable's own SSH over Wi-Fi. From then on, with the cable out, press Connect over Wi-Fi on Home. Wi-Fi only connects and disconnects when you press the button. The cable stays the faster link.</p>
        <div class="note warn mt"><svg><use href="#i-warn"/></svg><div>This makes the tablet's login reachable on your network. The app only logs in with its own key and only to this tablet, but the tablet's password works there too, so turn it on only on networks you trust.</div></div>
        <label class="check"><input type="checkbox" id="wzWifi" ${on ? "checked" : ""} ${this.wifiBusy ? "disabled" : ""}><div>${this.wifiBusy ? "Switching Wi-Fi…" : "Connect over Wi-Fi too"}${on && S_.cfg.wifi_host ? ` <span class="muted">(the tablet is at ${esc(S_.cfg.wifi_host)})</span>` : ""}</div></label>
        <div class="mt">${m ? `<div class="note ${m.ok ? "ok" : "warn"}"><svg><use href="#i-${m.ok ? "check" : "warn"}"/></svg><div>${esc(m.text)}</div></div>` : ""}</div>
        <p class="hint mt">Leave it off to use the cable only. You can change this any time in Settings.</p>`;
      }
      default: return `
        <div class="lbl">All set</div><h1 class="mt">That's it. It's plug and play from here.</h1>
        <p class="lead">Keep ReDrawable running. Whenever you plug in the tablet, it connects, turns on the pen and shows the tablet screen. Unplug it and your notebooks come straight back.</p>
        <div class="pane-title mt2">Where things are</div>
        <ol class="steps">
          <li><div><b>Title bar</b>: two lights for the tablet and the pen, and buttons that turn the pen in ${OSDESK()}, the tablet screen and shapes on and off.</div></li>
          <li><div><b>Home</b>: the tablet screen as it will look, with its paper, shapes and ink trail.</div></li>
          <li><div><b>Calibrate</b>: calibrate again, and choose the display and the part of the tablet you draw on.</div></li>
          <li><div><b>Pen feel</b> for pressure, and <b>Panel &amp; gestures</b> for the tablet's three panels (shortcut buttons, pen masks, tracing images) and finger gestures.</div></li>
        </ol>
        ${S_.cfg.model === "chiappa" ? `<div class="scroll-hint mt">
          <div class="sh-panel" aria-hidden="true"><div class="sh-list">${"<i></i>".repeat(8)}</div><span class="sh-touch"></span></div>
          <div><b>Panels scroll</b><div class="muted">Drag up or down with a finger. A tap presses.</div></div></div>` : ""}
        <div class="note mt"><svg><use href="#i-info"/></svg><div>${LINUX() ? "Krita, GIMP, Inkscape and Xournal++ get pressure and tilt through their normal tablet support. On Wayland, if Krita ignores the pen, start it with <code>QT_QPA_PLATFORM=xcb krita</code>." : "Photoshop: turn on <b>Pen Pressure</b> for brush size or opacity. Krita and Clip Studio: choose <b>Windows Ink</b> as the tablet input."}</div></div>`;
    }
  },

  wire() {
    for (const x of $$("#wzModel button")) x.onclick = async () => { await setKey("model", x.dataset.v); this._rendered = null; this.render(); };
    const b = $("#wzBackup"); if (b) b.onchange = () => { this.backedUp = b.checked; this.render(); };
    const d = $("#wzDev"); if (d) d.onchange = () => { this.devOn = d.checked; this.render(); };
    const p = $("#wzPair");
    if (p) {
      const go = async () => {
        const pw = $("#wzPw").value;
        if (!pw) return;
        this.busy = true; this.msg = null; this._rendered = null; this.render();
        const r = await api().install_key(pw);
        this.busy = false; this.msg = r; this.keyOk = r.ok; this._rendered = null;
        if (r.ok) api().connect();
        this.render();
      };
      p.onclick = go;
      $("#wzPw").onkeydown = e => { if (e.key === "Enter") go(); };
    }
    const c = $("#wzCal"); if (c) c.onclick = () => Cal.open();
    const w = $("#wzWifi");
    if (w) w.onchange = async () => {
      this.wifiBusy = true; this.wifiMsg = null; this.render();
      const r = await api().set_wifi(w.checked);
      this.wifiBusy = false; this.wifiMsg = r || null;
      await refresh();
      this.render();
    };
  },
};

$("#wzNext").onclick = () => {
  if (!Wizard.canNext()) return;
  if (Wizard.step === 4 && S && !S.connected) api().connect();

  if (Wizard.step === Wizard.steps.length - 1) {
    api().finish_onboarding();
    Wizard.close();
    go("home");
    return;
  }
  Wizard.step++;
  if (Wizard.skipDev(Wizard.step)) Wizard.step = Wizard.devAlready() ? 4 : 3;  // no reset, nothing to back up
  Wizard.render();
};
$("#wzBack").onclick = () => {
  if (!Wizard.step) return;
  Wizard.step--;
  if (Wizard.skipDev(Wizard.step) || (Wizard.step === 3 && Wizard.devAlready())) Wizard.step = 0;
  Wizard.render();
};
$("#wzSkip").onclick = () => Wizard.close();

// ------------------------------------------------------------------ panel buttons editor

// The tablet panel's foot is taller when it carries the front-light bar (companion_qml.cpp footH).
const lightShown = () => !!(S && S.model && S.model.frontlight);
const foot = () => lightShown() ? 240 : 120;
// a Light panel button on a tablet without a front light (rM1 / rM2): the tablet leaves its slot empty
const noLight = b => !!b && b.kind === "light" && !lightShown();
// The Move's panels are half as wide, one button across, and scroll (core.panel_px, companion
// "cols 1"). PScroll: how far each one is scrolled in the pictures, by the mouse wheel there.
const narrowPanels = () => !!(S && S.panel_cols === 1);
const PScroll = { left: 0, right: 0, mask: 0, trace: 0 };
// the button grid as the tablet lays it out: whole rows of about 120 px show when narrow
// (narrow: the side without the gestures button and light bar runs its buttons to the bottom, companion footOf)
function btnGeo(L, side) {
  const P = L ? L.P : S.panel_px, VH = L ? L.VH : S.view[1], area = VH - 190 - foot(), narrow = narrowPanels();
  const rows = narrow ? Math.max(1, Math.floor(area / 120)) : 8;
  const full = narrow && side && L && side !== L.main;
  return { narrow, cols: narrow ? 1 : 2, cw: narrow ? P : P / 2, ch: area / rows, top: 190, area: full ? VH - 190 - 8 : area };
}
// narrow: the gestures button shows one ringed dot, like a touch point (companion fingerIcon)
const fingerSvg = (sz, inv) => `<svg viewBox="0 0 56 56" style="width:${sz};height:auto;display:block;margin:auto" aria-label="Finger gestures">
  <circle cx="28" cy="28" r="20" fill="none" stroke="${inv ? "#fff" : "#000"}" stroke-width="4"/><circle cx="28" cy="28" r="8" fill="${inv ? "#fff" : "#000"}"/></svg>`;
function fingerDots(ctx, x0, y0, fg) {
  ctx.lineWidth = 4; ctx.strokeStyle = fg; ctx.fillStyle = fg;
  ctx.beginPath(); ctx.arc(x0 + 28, y0 + 28, 20, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.arc(x0 + 28, y0 + 28, 8, 0, Math.PI * 2); ctx.fill();
}
// where button i of a side sits (view pixels inside the panel), or null if scrolled out of sight
function btnRect(geo, i, side) {
  if (!geo.narrow) return { x: (i % 2) * geo.cw, y: geo.top + Math.floor(i / 2) * geo.ch };
  const y = geo.top + i * geo.ch - (PScroll[side] || 0);
  return y + geo.ch <= geo.top || y >= geo.top + geo.area ? null : { x: 0, y };
}
function btnIndexAt(geo, px, y, side) {
  if (y < geo.top || y >= geo.top + geo.area) return -1;
  if (geo.narrow) return Math.floor((y - geo.top + (PScroll[side] || 0)) / geo.ch);
  return Math.floor((y - geo.top) / geo.ch) * 2 + (px < geo.cw ? 0 : 1);
}
// scroll a narrow panel by the wheel: true if it took it
function scrollPanel(key, dy, total, shown) {
  if (!narrowPanels()) return false;
  const v = Math.max(0, Math.min(Math.max(0, total - shown), (PScroll[key] || 0) + dy));
  if (v === PScroll[key]) return true;
  PScroll[key] = v; Scr.draw(); if (view === "panel") { Panel.sig = ""; Panel.render(); }
  return true;
}
// the light bar as the tablet draws it: "Light N%" over ten steps, black up to the level
function lightBar(ctx, x, y, w, F) {
  const lv = S.light ?? S.cfg.light_level, pct = lv == null ? -1 : lv;
  ctx.fillStyle = "#000"; ctx.font = `bold 21px ${F}`; ctx.textBaseline = "top";
  if (!narrowPanels()) ctx.fillText(pct > 0 ? `Light ${pct}%` : pct === 0 ? "Light off" : "Light", x + 6, y - 34);
  ctx.textBaseline = "alphabetic";
  const cw = (w - 36) / 10;
  for (let i = 0; i < 10; i++) {
    const cx = x + i * (cw + 4);
    ctx.fillStyle = (i + 1) * 10 <= pct ? "#000" : "#fff";
    roundRect(ctx, cx + 1.5, y + 1.5, cw - 3, 63, 6); ctx.fill();
    ctx.strokeStyle = "#000"; ctx.lineWidth = 3; ctx.stroke();
  }
}

// The panel mock-up is drawn from the tablet's own numbers (core.PANEL_PX, TAB_PX and the
// companion's header/footer/rows), scaled down, so what you see is what the tablet shows.
const Panel = {
  sel: 0,
  btns: null,       // working copy of the side's buttons (cfg.panel_buttons / panel_buttons_right)
  side: "left",     // which panel the editor shows
  key() { return this.side === "right" ? "panel_buttons_right" : "panel_buttons"; },
  defaults() {  // a built-in preset's own layout, else the general one
    const name = ((S.cfg.panel_profiles || [])[S.cfg.panel_profile] || {}).name, p = (S.presets || {})[name];
    if (p) return p[this.side];
    return this.side === "right" ? S.default_buttons_right : S.default_buttons;
  },
  // Edit Left / Right: unfold that panel and show it close up; the same button again (or "Whole
  // tablet") shows the whole tablet. zoomY scrolls the close-up (mouse wheel).
  zoomed: false, zoomY: 0,
  async editSide(side) {
    if (side === this.side && this.zoomed) { this.zoomed = false; this.render(); return; }
    this.zoomed = true; this.zoomY = 0;
    await this.setSide(side);
    const key = side === "right" ? "panel_open_right" : "panel_open";
    const on = S.cfg.panel === side || S.cfg.panel === "both";   // a switched-off panel is only drawn here, nothing changes on the tablet
    if (on && S.cfg[key] === false) { S.cfg[key] = true; setKey(key, true).then(refresh); }
    this.sig = ""; this.render();
  },
  zoomAt(w, h, L, fitK) {
    if (!this.zoomed) return null;
    const pad = 16, W = L.P || S.panel_px;
    // about 60 % of the tablet's height in view, the panel at most 60 % of the picture's width
    const k = Math.min((h - 2 * pad) / (0.6 * L.VH), 0.6 * w / W, 1.2);
    if (k <= fitK * 1.15) return null;  // already as big as it gets
    const right = this.side === "right", full = L.VH * k + 2 * pad;
    this.zoomY = Math.max(0, Math.min(this.zoomY, full - h));
    const ox = right ? w - pad - L.VW * k : pad;
    return { k, ox, oy: pad - this.zoomY };
  },
  async setSide(side) {
    if (side === this.side) return;
    await this.flush();
    this.side = side; this.btns = null; this.sel = 0; this.sig = "";
    for (const b of $$("#pmSide button")) b.classList.toggle("on", b.dataset.v === side);
    this.render(); this.fill(true);
  },
  sig: "",          // what the mock-up was last drawn from
  recording: false,
  HEAD: 190, ROWS: 8,

  PRESETS: [
    ["Undo", "shortcut", "ctrl+z"], ["Redo", "shortcut", "ctrl+shift+z"], ["Save", "shortcut", "ctrl+s"],
    ["Brush", "shortcut", "b"], ["Eraser", "shortcut", "e"], ["Size -", "shortcut", "["], ["Size +", "shortcut", "]"],
    ["Hand", "hold", "space"], ["Pick", "hold", "alt"], ["Rotate", "hold", "r"], ["Ctrl", "hold", "ctrl"],
    ["Shift", "hold", "shift"], ["Alt", "hold", "alt"], ["Zoom -", "shortcut", "ctrl+-"], ["Zoom +", "shortcut", "ctrl+="],
    ["Fit", "shortcut", "ctrl+0"], ["Move", "shortcut", "v"], ["Lasso", "shortcut", "l"], ["Fill", "shortcut", "g"],
    ["Swap col", "shortcut", "x"], ["Deselect", "shortcut", "ctrl+d"], ["Transform", "shortcut", "ctrl+t"],
    ["New layer", "shortcut", "ctrl+shift+n"], ["Copy", "shortcut", "ctrl+c"], ["Paste", "shortcut", "ctrl+v"],
    ["Pen", "pen", ""], ["Shapes", "snap", ""], ["Clear", "clear", ""], ["Move image", "trace", ""], ["Light", "light", ""], ["Invert", "mask", ""],
  ],
  // Linux: Krita's default keys (as core.KRITA_LEFT / KRITA_RIGHT, checked against Krita's source)
  LINUX_PRESETS: [
    ["Undo", "shortcut", "ctrl+z"], ["Redo", "shortcut", "ctrl+shift+z"], ["Save", "shortcut", "ctrl+s"],
    ["Brush", "shortcut", "b"], ["Eraser", "shortcut", "e"], ["Size -", "shortcut", "["], ["Size +", "shortcut", "]"],
    ["Hand", "hold", "space"], ["Pick", "hold", "ctrl"], ["Rotate", "hold", "shift+space"], ["Ctrl", "hold", "ctrl"],
    ["Shift", "hold", "shift"], ["Alt", "hold", "alt"], ["Zoom -", "shortcut", "ctrl+-"], ["Zoom +", "shortcut", "ctrl+="],
    ["Fit", "shortcut", "2"], ["100%", "shortcut", "ctrl+0"], ["Reset rot", "shortcut", "5"], ["Mirror", "shortcut", "m"],
    ["Move", "shortcut", "t"], ["Rect sel", "shortcut", "ctrl+r"], ["Fill", "shortcut", "f"], ["Gradient", "shortcut", "g"],
    ["Swap col", "shortcut", "x"], ["Deselect", "shortcut", "ctrl+shift+a"], ["Transform", "shortcut", "ctrl+t"],
    ["New layer", "shortcut", "insert"], ["Copy", "shortcut", "ctrl+c"], ["Paste", "shortcut", "ctrl+v"],
    ["Pen", "pen", ""], ["Shapes", "snap", ""], ["Clear", "clear", ""], ["Move image", "trace", ""], ["Light", "light", ""], ["Invert", "mask", ""],
  ],

  label(spec) {
    const L = (S && S.key_labels) || {};
    return String(spec || "").split("+").filter(Boolean).map(n => L[n] || n.toUpperCase()).join(" ");
  },
  valid(spec) {
    const names = String(spec || "").toLowerCase().replace(/\s/g, "").split("+").filter(Boolean);
    if (!names.length) return { ok: false, why: "Type a key, or press Record." };
    const bad = names.find(n => !S.key_names.includes(n));
    return bad ? { ok: false, why: `"${bad}" isn't a key this app knows.` } : { ok: true, spec: names.join("+") };
  },
  sub(b) {
    if (b.kind === "shortcut") return this.label(b.keys);
    if (b.kind === "hold") return "holds " + this.label(b.keys);
    if (b.kind === "pen") return S.output ? "on" : "off";
    if (b.kind === "snap") return S.cfg.snap ? "on" : "off";
    if (b.kind === "clear") return "tablet ink";
    if (b.kind === "trace") return S.cfg.trace_adjust ? "moving" : "image";
    if (b.kind === "light") return S.light != null ? S.light + "%" : "";
    if (b.kind === "mask") return S.cfg.mask_invert ? "inverted" : "normal";
    return "";
  },

  render() {
    if (!S || !S.cfg[this.key()]) return;
    const saved = JSON.stringify(S.cfg[this.key()]);
    if (!this.btns || (!this.dirty && saved !== JSON.stringify(this.btns))) this.btns = JSON.parse(saved);
    if (view !== "panel") return;
    this.renderProfiles();
    const sig = JSON.stringify([this.btns, this.sel, S.cfg, S.view, this.side, S.output, S.light, S.mask_vers, this.zoomed, this.zoomY]);
    if (sig !== this.sig) { this.sig = sig; this.draw(); }
    if (!this.recording && document.activeElement !== $("#peName") && document.activeElement !== $("#peKeys")) this.fill();
    this.placeCard();
    this.renderTaps();
    this.renderTop();
    for (const b of $$("[data-sticker]")) b.onclick = () => Hybrid.pickSticker(b.dataset.sticker);
    for (const b of $$("[data-unsticker]")) {
      b.disabled = !(S.cfg.stickers || {})[b.dataset.unsticker];
      b.onclick = () => api().clear_sticker(b.dataset.unsticker).then(refresh);
    }
    for (const r of $$("[data-fx]")) {  // brightness / contrast / saturation / scale for each side's sticker
      const [side, k] = r.dataset.fx.split(":"), has = !!(S.cfg.stickers || {})[side], v = r.nextElementSibling;
      r.closest(".range-row").classList.toggle("is-off", !has);
      if (document.activeElement !== r) r.value = Hybrid.stickerFx(side)[k];
      v.textContent = r.value + "%"; paintRange(r);
      r.oninput = () => { v.textContent = r.value + "%"; paintRange(r); };
      r.onchange = () => Hybrid.restyleSticker(side, { ...Hybrid.stickerFx(side), [k]: +r.value });
    }
  },

  // ---- the hybrid top row: F1-F12, each replaceable by a shortcut (cfg kb_top)
  renderTop() {
    const box = $("#topList");
    if (!box || !S.cfg || box.contains(document.activeElement) || this.recTop) return;
    const top = S.cfg.kb_top || {}, sig = JSON.stringify(top);
    if (box.dataset.sig === sig) return;
    box.dataset.sig = sig;
    box.innerHTML = Array.from({ length: 12 }, (_, i) => {
      const slot = "f" + (i + 1), t = top[slot] || { t: "", keys: "" };
      return `<div class="tap" data-slot="${slot}">
        <div class="tap-name">F${i + 1}</div>
        <input class="input" data-f="t" maxlength="32" placeholder="title" value="${esc(t.t)}">
        <input class="input mono" data-f="keys" placeholder="F${i + 1}" value="${esc(t.keys)}">
        <button class="btn blue" data-rec>Record</button></div>`;
    }).join("");
    for (const row of $$(".tap", box)) {
      const slot = row.dataset.slot;
      for (const inp of $$("input", row)) inp.onchange = () => {
        const t = { ...((S.cfg.kb_top || {})[slot] || { t: "", keys: "" }) };
        if (inp.dataset.f === "keys" && inp.value.trim()) {
          const v = this.valid(inp.value);
          if (!v.ok) { toast(v.why); inp.value = t.keys; return; }
          t.keys = v.spec;
        } else t[inp.dataset.f] = inp.value.trim();
        this.setTop(slot, t);
      };
      $("[data-rec]", row).onclick = e => {
        if (this.recTop === slot) { this.record(false); return; }
        if (this.recording) this.record(false);
        this.recTop = slot;
        this.record(true);
        e.target.textContent = "Press keys…";
        e.target.classList.add("rec");
      };
    }
  },
  setTop(slot, t) {
    const top = { ...(S.cfg.kb_top || {}) };
    if (t.keys) top[slot] = t; else delete top[slot];
    S.cfg.kb_top = top;
    $("#topList").dataset.sig = "";
    setKey("kb_top", top).then(refresh);
  },

  // ---- tap gestures
  renderTaps() {
    const box = $("#tapList");
    if (!S.taps || box.contains(document.activeElement) || this.recTap) return;
    const sig = JSON.stringify(S.taps);
    if (box.dataset.sig === sig) return;
    box.dataset.sig = sig;
    box.innerHTML = Object.entries(S.tap_slots).map(([slot, name]) => {
      const t = S.taps[slot] || { t: "", keys: "" };
      return `<div class="tap" data-slot="${slot}">
        <div class="tap-name">${esc(name)}</div>
        <input class="input" data-f="t" maxlength="20" placeholder="title" value="${esc(t.t)}">
        <input class="input mono" data-f="keys" placeholder="off" value="${esc(t.keys)}">
        <button class="btn blue" data-rec>Record</button></div>`;
    }).join("");
    for (const row of $$(".tap", box)) {
      const slot = row.dataset.slot;
      for (const inp of $$("input", row)) inp.onchange = () => {
        const t = { ...S.taps[slot] };
        if (inp.dataset.f === "keys" && inp.value.trim()) {
          const v = this.valid(inp.value);
          if (!v.ok) { toast(v.why); inp.value = t.keys; return; }
          t.keys = v.spec;
        } else t[inp.dataset.f] = inp.value.trim();
        this.setTap(slot, t);
      };
      $("[data-rec]", row).onclick = e => {
        if (this.recTap === slot) { this.record(false); return; }
        if (this.recording) this.record(false);
        this.recTap = slot;
        this.record(true);
        e.target.textContent = "Press keys…";
        e.target.classList.add("rec");
      };
    }
  },
  setTap(slot, t) {
    S.taps = { ...S.taps, [slot]: t };
    $("#tapList").dataset.sig = "";
    setKey("taps", S.taps).then(refresh);
  },

  // ---- profiles: named button sets, cycled with the arrows on the tablet
  profRow(px, W, T) {
    const profs = S.cfg.panel_profiles || [], many = profs.length > 1;
    const name = (profs[S.cfg.panel_profile] || {}).name || "";
    const tri = (left, flip) => `<svg viewBox="0 0 22 30" style="${left ? "left" : "right"}:${px(16)};width:${px(22)};height:${px(30)}">
      <path d="${flip ? "M22 0L0 15L22 30Z" : "M0 0L22 15L0 30Z"}" fill="#000"/></svg>`;
    return `<div class="pm-prof" title="Tap the arrows on the tablet to switch profile"
      style="left:${px(16)};top:${px(T + 10)};width:${px(W - 32)};height:${px(72)};border-radius:${px(14)};border-width:${px(3)};
      font-size:${px(26)};padding:0 ${px(many ? 56 : 12)}">${many ? tri(true, true) : ""}<span>${esc(name)}</span>${many ? tri(false, false) : ""}</div>`;
  },
  renderProfiles() {
    const profs = S.cfg.panel_profiles || [], cur = S.cfg.panel_profile || 0;
    const list = $("#profList"), sig = JSON.stringify([profs.map(p => p.name), cur]);
    if (list.dataset.sig !== sig) {
      list.dataset.sig = sig;
      list.innerHTML = profs.map((p, i) => `<div role="option" data-i="${i}" class="${i === cur ? "on" : ""}" aria-selected="${i === cur}">${esc(p.name)}</div>`).join("");
    }
    if (document.activeElement !== $("#profName")) $("#profName").value = (profs[cur] || {}).name || "";
    $("#profDel").disabled = profs.length < 2;
    const tm = (profs[cur] || {}).touch || "shortcuts";
    for (const b of $$("#profTouch button")) b.classList.toggle("on", b.dataset.v === tm);
  },
  async flush() {  // a pending button edit belongs to the profile it was made in
    if (!this.t) return;
    clearTimeout(this.t); this.t = null;
    if (this.dirty) { await setKey(this.key(), this.btns); this.dirty = false; }
  },
  async setProfiles(profs, cur) {
    await this.flush();
    await setKey("panel_profiles", profs);
    if (cur !== undefined) await setKey("panel_profile", cur);
    this.btns = null; this.sel = 0;
    await refresh();
  },
  async switchProfile(i) {
    await this.flush();
    await setKey("panel_profile", i);
    this.btns = null; this.sel = 0;
    await refresh();
  },
  initProfiles() {
    const copy = o => JSON.parse(JSON.stringify(o));
    const profs = () => copy(S.cfg.panel_profiles || []);
    // one field: a click opens the list, a double-click renames the profile in place
    const name = $("#profName"), list = $("#profList"), chev = $("#profChev");
    const show = (on = list.hidden) => { list.hidden = !on; chev.setAttribute("aria-expanded", on); };
    const edit = () => { show(false); name.readOnly = false; name.focus(); name.select(); };
    this.editName = edit;
    chev.onclick = e => { e.stopPropagation(); show(); };
    name.onclick = e => { if (name.readOnly) { e.stopPropagation(); show(); } };
    name.ondblclick = edit;
    name.onblur = () => { name.readOnly = true; };
    name.onkeydown = e => {
      if (e.key === "Enter") name.blur();
      else if (e.key === "Escape") { name.value = (profs()[S.cfg.panel_profile] || {}).name || ""; name.blur(); }
      else if (e.key === "ArrowDown" && e.altKey) { e.preventDefault(); show(true); }
    };
    list.onclick = e => { const d = e.target.closest("[data-i]"); if (d) { show(false); this.switchProfile(+d.dataset.i); } };
    document.addEventListener("click", e => { if (!e.target.closest("#profCombo")) show(false); });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && !list.hidden) show(false); });
    for (const b of $$("#profTouch button")) b.onclick = () => {
      const p = profs();
      if (p[S.cfg.panel_profile].touch === b.dataset.v) return;
      p[S.cfg.panel_profile].touch = b.dataset.v;
      this.setProfiles(p);
      // the desktop gets the raw touches, so the tablet's own gestures go off (and back on with Shortcuts)
      setKey("gestures", b.dataset.v === "shortcuts").then(refresh);
    };
    $("#profName").onchange = e => {
      const p = profs(), name = e.target.value.trim();
      if (!name) { e.target.value = p[S.cfg.panel_profile].name; return; }
      p[S.cfg.panel_profile].name = name;
      this.setProfiles(p);
    };
    const add = (name, buttons, right) => {
      const p = profs();
      p.push({ name, buttons: copy(buttons), buttons_right: copy(right) });
      this.setProfiles(p, p.length - 1).then(() => this.editName());
    };
    $("#profNew").onclick = async () => { await this.flush(); add(`Profile ${S.cfg.panel_profiles.length + 1}`, S.default_buttons, S.default_buttons_right); };
    $("#profDup").onclick = async () => {
      await this.flush();
      add(S.cfg.panel_profiles[S.cfg.panel_profile].name + " copy", S.cfg.panel_buttons, S.cfg.panel_buttons_right);
    };
    $("#profPresets").onclick = async () => {
      await this.flush();
      const p = profs(), have = new Set(p.map(x => x.name.toLowerCase()));
      const todo = Object.entries(S.presets || {}).filter(([n]) => !have.has(n.toLowerCase()));
      if (!todo.length) return toast("All the built-in sets are already in your profiles.");
      for (const [name, b] of todo) p.push({ name, buttons: copy(b.left), buttons_right: copy(b.right), touch: "shortcuts" });
      this.setProfiles(p, S.cfg.panel_profile).then(() => toast(`Added ${todo.map(([n]) => n).join(", ")}.`));
    };
    let armed = 0;
    $("#profDel").onclick = () => {  // two clicks, so a stray one can't lose a layout
      const b = $("#profDel");
      if (Date.now() - armed > 3000) { armed = Date.now(); b.textContent = "Sure?"; setTimeout(() => b.textContent = "Delete", 3000); return; }
      armed = 0; b.textContent = "Delete";
      const p = profs(), cur = S.cfg.panel_profile;
      const gone = p.splice(cur, 1)[0];
      this.setProfiles(p, Math.max(0, cur - 1)).then(() => toast(`Deleted "${gone.name}".`));
    };
  },

  lightRow(px, W, vh) {  // the front-light bar at the foot of the panel, as the tablet draws it
    const lv = S.light ?? S.cfg.light_level, pct = lv == null ? -1 : lv, cw = (W - 32 - 36) / 10;
    let cells = "";
    for (let i = 0; i < 10; i++) cells += `<i style="left:${px(16 + i * (cw + 4))};top:${px(vh - 92)};width:${px(cw)};height:${px(66)};border-width:${px(3)};border-radius:${px(6)};background:${(i + 1) * 10 <= pct ? "#000" : "#fff"}"></i>`;
    return `<div class="pm-light" title="Tap or drag along it on the tablet to set the front light">
      ${narrowPanels() ? "" : `<b style="left:${px(22)};top:${px(vh - 126)};font-size:${px(21)}">${pct > 0 ? `Light ${pct}%` : pct === 0 ? "Light off" : "Light"}</b>`}${cells}</div>`;
  },

  canvasClick(e) {  // the parts of the picture drawn by Scr: the other panel, the mask strip, the tabs
    const g = this.geo, f = g && this.canvasHit(e);
    if (f) f();
  },
  canvasHit(e) {
    const g = this.geo, L = g.L, r = e.currentTarget.getBoundingClientRect();
    const x = (e.clientX - r.left - g.ox) / g.k, y = (e.clientY - r.top - g.oy) / g.k;
    // a button on the other panel: edit that panel, with the button picked
    const other = this.side === "left" ? "right" : "left";
    const x0 = other === "right" ? L.VW - L.P : 0, i = btnIndexAt(btnGeo(L, other), x - x0, y, other);
    if ((other === "left" ? L.wL : L.wR) && x >= x0 && x < x0 + L.P && i >= 0 && i < 16) {
      return () => this.setSide(other).then(() => { this.sel = i; this.sig = ""; this.cardOpen = true; this.render(); this.fill(true); this.placeCard(); });
    }
    const keep = Scr.L;
    Scr.L = L;
    const f = Scr.hit([x, y]);
    Scr.L = keep;
    return f;
  },

  draw() {
    const wrap = $("#pmWrap"), [vw, vh] = S.view, right = this.side === "right";
    const P = S.cfg.panel, here = P === this.side || P === "both", main = this.side === (P === "right" ? "right" : "left");
    const W = S.panel_px, T = S.tab_px;
    // the whole tablet as Home draws it (other panel, mask strip, paper), with this panel on top to edit
    if (!$(".pm-cv", wrap)) {
      wrap.innerHTML = `<canvas class="pm-cv"></canvas><div class="pm-ov"></div>
        <button class="btn pm-unzoom" hidden data-tip="Back to the whole tablet">Whole tablet</button>`;
      $(".pm-unzoom", wrap).onclick = () => { this.zoomed = false; this.render(); };
      wrap.addEventListener("wheel", e => {
        const g = this.geo, r = $(".pm-cv", wrap).getBoundingClientRect();
        if (g && Scr.wheelPanelAt(g, [(e.clientX - r.left - g.ox) / g.k, (e.clientY - r.top - g.oy) / g.k], e.deltaY)) { e.preventDefault(); return; }
        if (!this.zoomed) return;
        e.preventDefault();
        this.zoomY += e.deltaY; this.render();
      }, { passive: false });
      $(".pm-cv", wrap).onclick = e => this.canvasClick(e);
      $(".pm-cv", wrap).onmousemove = e => { e.currentTarget.style.cursor = this.geo && this.canvasHit(e) ? "pointer" : "default"; };
    }
    const g = Scr.drawTo($(".pm-cv", wrap), (w, h, L, k) => this.zoomAt(w, h, L, k));
    if (!g) return;
    const zb = $(".pm-unzoom", wrap);
    if (zb) zb.hidden = !(this.zoomed && Math.abs(g.k - Math.min((wrap.clientWidth - 32) / g.L.VW, (wrap.clientHeight - 32) / g.L.VH)) > 1e-3);
    const k = g.k;
    this.geo = g;
    const px = v => (v * k).toFixed(1) + "px";
    const FOOT = foot(), geo = btnGeo({ P: W, VH: vh, main: main ? this.side : "" }, this.side), cw = geo.cw, ch = geo.ch;
    const open = (right ? S.cfg.panel_open_right : S.cfg.panel_open) !== false;
    // like the tablet's Text.HorizontalFit: shrink long text to the button, down to a minimum
    const fit = (t, size, min, em) => Math.max(min, Math.min(size, (cw - 28) / (Math.max(1, String(t).length) * em)));
    // (0.94: letters come out a little wider at the picture's small size than the measurement says)
    const title = (t) => fitLabel(t, (cw - 28) * 0.94, ch - 64, 28, 16, "bold", getComputedStyle(wrap).fontFamily);
    let cells = "";
    this.btns.forEach((b, i) => {
      const r = btnRect(geo, i, this.side);
      if (!r) return;
      const x = r.x + 8, y = r.y + 8 - (geo.narrow ? geo.top : 0);  // narrow: inside the scrolling box
      const none = b.kind === "none" || noLight(b);
      cells += `<div class="pm-cell${none ? " none" : ""}${i === this.sel ? " sel" : ""}" draggable="true" data-i="${i}"
        style="left:${px(x)};top:${px(y)};width:${px(cw - 16)};height:${px(ch - 16)};border-radius:${px(14)};border-width:${px(3)}">
        ${none ? `<span class="pm-empty" style="font-size:${px(18)}">${noLight(b) ? "no light" : "empty"}</span>` :
        `<b style="font-size:${px(title(b.t).size)}">${title(b.t).lines.map(esc).join("<br>")}</b><span style="font-size:${px(fit(this.sub(b), 18, 12, 0.56))}">${esc(this.sub(b))}</span>`}</div>`;
    });
    const chev = `<svg viewBox="0 0 30 36" style="width:${px(30)};height:${px(36)};transform:rotate(${(right === open) ? 180 : 0}deg)">
      <path d="M28 0L2 18L28 36Z" fill="#000"/></svg>`;
    // Edit on a panel that is switched off: it is drawn anyway (dashed, on its own ground), so its
    // buttons can be set up before it is switched on
    const ghost = !here && this.zoomed;
    const panel = `<div class="pm-panel${ghost ? " pm-off" : ""}" style="width:${px(W)};height:${px(vh)};${right ? "right:0" : "left:0"}">
        <div class="pm-edge" style="${right ? "left:0" : "right:0"};width:${px(3)}"></div>
        ${this.profRow(px, W, T)}
        ${geo.narrow ? `<div class="pm-scroll" style="position:absolute;left:0;top:${px(geo.top)};width:${px(W)};height:${px(geo.area)};overflow:hidden">${cells}</div>
          ${this.btns.length * ch > geo.area ? `<i class="pm-sbar" style="position:absolute;${right ? `left:${px(W - 7)}` : `left:${px(3)}`};top:${px(geo.top + PScroll[this.side] / (this.btns.length * ch) * geo.area)};width:${px(4)};height:${px(Math.max(24, geo.area * geo.area / (this.btns.length * ch)))};background:#000;border-radius:${px(2)}"></i>` : ""}` : cells}
        ${main && S.cfg.gestures !== false ? `<div class="pm-gbtn" title="On the tablet this opens a list of the finger gestures; see Tap gestures here"
          style="left:${px(16)};top:${px(vh - FOOT + 24)};width:${px(W - 32)};height:${px(72)};border-radius:${px(14)};border-width:${px(3)};font-size:${px(24)}">${geo.narrow ? fingerSvg(px(56), false) : "Finger gestures"}</div>` : ""}
        ${main && lightShown() ? this.lightRow(px, W, vh) : ""}
      </div>`;
    const ov = $(".pm-ov", wrap);
    Object.assign(ov.style, { left: g.ox + "px", top: g.oy + "px", width: vw * k + "px", height: vh * k + "px" });
    ov.innerHTML = (here ? open : ghost) ? panel : "";
    Duck.draw();
    $("#pmNote").textContent = !here ? `${this.side === "right" ? "Right" : "Left"} panel: off on the tablet` :
      open ? `${this.side === "right" ? "Right" : "Left"} panel` : "Panel folded";
    $("#pmNote").dataset.tip = !here ? "Edit shows it here so its buttons can be set. Panels switches it on." :
      open ? `Tablet screen ${vw} × ${vh} px, panel ${W} px wide.` : "Click the corner tab in the picture (or on the tablet) to unfold it and edit its buttons.";
    for (const c of $$(".pm-cell", wrap)) {
      c.onclick = () => { this.sel = +c.dataset.i; this.cardOpen = true; this.render(); this.fill(true); this.placeCard(); };
      c.ondragstart = e => { e.dataTransfer.setData("text/plain", c.dataset.i); c.classList.add("drag"); };
      c.ondragend = () => c.classList.remove("drag");
      c.ondragover = e => { e.preventDefault(); c.classList.add("over"); };
      c.ondragleave = () => c.classList.remove("over");
      c.ondrop = e => {
        e.preventDefault();
        const a = +e.dataTransfer.getData("text/plain"), b = +c.dataset.i;
        if (a === b || isNaN(a)) return;
        [this.btns[a], this.btns[b]] = [this.btns[b], this.btns[a]];
        this.sel = b;
        this.save();
      };
    }
  },

  // The editor card sits beside the selected button: to its right for the left panel, to its left
  // for the right one, kept inside the window. Hidden until a button is clicked, and off this tab.
  placeCard() {
    const card = $("#peEditor"), cell = $("#pmWrap .pm-cell.sel");
    const show = !!(this.cardOpen && cell && view === "panel" && peTab === "panels");
    card.hidden = !show;
    if (!show) return;
    // beside the whole panel, so the card never covers the button's neighbours; level with the button
    const r = cell.getBoundingClientRect(), pr = (cell.closest(".pm-panel") || cell).getBoundingClientRect();
    const w = card.offsetWidth, h = card.offsetHeight, m = 12;
    const right = this.side === "right", roomRight = innerWidth - pr.right - 14 - m >= w, roomLeft = pr.left - 14 - m >= w;
    const toRight = right ? !roomLeft && roomRight : roomRight || !roomLeft;
    const x = toRight ? Math.min(pr.right + 14, innerWidth - w - m) : Math.max(m, pr.left - 14 - w);
    const y = Math.max(52, Math.min(r.top + r.height / 2 - 60, innerHeight - h - 40));
    card.style.left = x + "px"; card.style.top = y + "px";
  },
  closeCard() { this.cardOpen = false; this.placeCard(); },

  fill(force) {
    const b = this.btns[this.sel];
    $("#peTitle").textContent = narrowPanels() ? `Button ${this.sel + 1}`
      : `Button ${this.sel + 1} · row ${Math.floor(this.sel / 2) + 1}, ${this.sel % 2 ? "right" : "left"}`;
    $("#peName").value = b.t;
    for (const x of $$("#peKinds button")) {
      x.classList.toggle("on", x.dataset.k === b.kind);
      if (x.dataset.k === "light") x.hidden = !lightShown() && b.kind !== "light";  // rM1 / rM2 have no front light
    }
    for (const o of $$("#pePreset option")) { const p = this.PRESETS[+o.value]; if (o.value !== "" && p) o.hidden = p[1] === "light" && !lightShown(); }
    const keyed = b.kind === "shortcut" || b.kind === "hold";
    $("#peKeysRow").style.display = keyed ? "" : "none";
    if (force || document.activeElement !== $("#peKeys")) $("#peKeys").value = b.keys;
    if (keyed && !this.recording) this.hint(b.keys ? "Sends " + this.label(b.keys) + (b.kind === "hold" ? ", held down" : "") : "No key yet.");
    $("#pePreset").value = "";
  },
  hint(t, bad) { const h = $("#peKeysHint"); h.textContent = t; h.classList.toggle("bad", !!bad); },

  save() {
    this.dirty = true;
    this.sig = "";
    this.render();
    clearTimeout(this.t);
    this.t = setTimeout(async () => {
      await setKey(this.key(), this.btns);
      this.dirty = false;
      refresh();
    }, 250);
  },

  edit(patch) { Object.assign(this.btns[this.sel], patch); this.save(); this.fill(true); },

  // KeyboardEvent.code (layout independent) -> the key names core/keys.py knows
  codeName(code) {
    let m;
    if ((m = /^Key([A-Z])$/.exec(code))) return m[1].toLowerCase();
    if ((m = /^(?:Digit|Numpad)([0-9])$/.exec(code))) return m[1];
    if ((m = /^F([0-9]{1,2})$/.exec(code))) return "f" + m[1];
    return {
      Space: "space", Enter: "enter", NumpadEnter: "enter", Escape: "esc", Backspace: "backspace", Tab: "tab",
      Delete: "delete", Insert: "insert", Home: "home", End: "end", PageUp: "pageup", PageDown: "pagedown",
      ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down",
      BracketLeft: "[", BracketRight: "]", Backslash: "\\", Semicolon: ";", Quote: "'", Comma: ",", Period: ".",
      Slash: "/", Backquote: "`", Minus: "-", Equal: "=", NumpadSubtract: "-",
      ControlLeft: "ctrl", ControlRight: "ctrl", ShiftLeft: "shift", ShiftRight: "shift",
      AltLeft: "alt", AltRight: "alt", MetaLeft: "win", MetaRight: "win",
    }[code] || null;
  },

  // Record: the first key (with any modifiers held) ends it; Esc or a click anywhere else cancels.
  // recTap = a tap-gesture slot, recRot = the rotate key; otherwise the selected panel button.
  record(on) {
    this.recording = on;
    this.mods = [];
    const own = on && !this.recTap && !this.recRot && !this.recTop;
    $("#peRecord").textContent = own ? "Cancel" : "Record";
    $("#peRecord").classList.toggle("rec", own);
    if (own) this.hint("Press the keys now. Esc cancels.");
    if (!on) {
      // the focused Record button kept the tap list from redrawing, so it stayed on "Press keys…"
      if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
      for (const b of $$("[data-rec], #rotRecord")) { b.textContent = "Record"; b.classList.remove("rec"); }
      if (this.recTap) { this.recTap = null; $("#tapList").dataset.sig = ""; this.renderTaps(); }
      if (this.recTop) { this.recTop = null; $("#topList").dataset.sig = ""; this.renderTop(); }
      this.recRot = false;
      this.fill(true);
    }
  },
  recordRotate() {
    if (this.recRot) { this.record(false); return; }
    if (this.recording) this.record(false);
    this.recRot = true;
    this.record(true);
    $("#rotRecord").textContent = "Press keys…";
    $("#rotRecord").classList.add("rec");
  },
  onKey(e) {
    if (!this.recording) return;
    e.preventDefault();
    e.stopPropagation();
    const n = this.codeName(e.code);
    // Esc alone cancels; with a modifier held (Ctrl+Esc ...) it is recorded
    if (e.type === "keydown" && e.code === "Escape" && !this.mods.length) { this.record(false); return; }
    if (e.type === "keydown") {
      if (!n) { this.hint(`That key (${e.code}) can't be sent yet.`, true); if (this.recTap || this.recRot || this.recTop) toast(`That key (${e.code}) can't be sent yet.`); return; }
      if (["ctrl", "shift", "alt", "win"].includes(n)) {
        if (!this.mods.includes(n)) this.mods.push(n);
        if (!this.recTap && !this.recRot && !this.recTop) this.hint(this.label(this.mods.join("+")) + " +");
        return;
      }
      this.finish([...this.order(this.mods), n].join("+"));
    } else if (e.type === "keyup" && n && this.mods.includes(n)) {
      this.finish(this.order(this.mods).join("+"));  // modifiers alone, e.g. a "hold Ctrl" button
    }
  },
  order(mods) { return ["ctrl", "shift", "alt", "win"].filter(m => mods.includes(m)); },
  finish(spec) {
    if (this.recRot) {
      this.record(false);
      S.cfg.rotate_keys = spec;
      $("#rotKeys").value = spec;
      setKey("rotate_keys", spec).then(refresh);
      return;
    }
    if (this.recTop) {
      const slot = this.recTop, t = { ...((S.cfg.kb_top || {})[slot] || { t: "" }), keys: spec };
      if (!t.t) t.t = this.label(spec).slice(0, 10);
      this.record(false);
      this.setTop(slot, t);
      return;
    }
    if (this.recTap) {
      const slot = this.recTap, t = { ...S.taps[slot], keys: spec };
      if (!t.t) t.t = this.label(spec);
      this.record(false);
      this.setTap(slot, t);
      return;
    }
    this.recording = false;
    const b = this.btns[this.sel];
    const patch = { keys: spec };
    if (b.kind !== "shortcut" && b.kind !== "hold") patch.kind = "shortcut";
    if (!b.t) patch.t = this.label(spec).slice(0, 32);
    this.record(false);
    this.edit(patch);
  },

  init() {
    $("#pePreset").innerHTML = `<option value="">Choose…</option>` +
      this.PRESETS.map((p, i) => `<option value="${i}">${p[0]}${p[2] ? "  ·  " + (p[1] === "hold" ? "hold " : "") + p[2] : ""}</option>`).join("");
    $("#pePreset").onchange = e => {
      const p = this.PRESETS[+e.target.value];
      if (p) this.edit({ t: p[0], kind: p[1], keys: p[2] });
    };
    $("#peName").oninput = e => { this.btns[this.sel].t = e.target.value.slice(0, 32); this.save(); };
    $("#peKeys").onchange = e => {
      const v = this.valid(e.target.value);
      if (!v.ok) { this.hint(v.why, true); return; }
      this.edit({ keys: v.spec });
    };
    for (const x of $$("#peKinds button")) x.onclick = () => {
      const k = x.dataset.k, b = this.btns[this.sel];
      const patch = { kind: k };
      if ((k === "shortcut" || k === "hold") && !b.keys) { this.btns[this.sel].kind = k; this.fill(true); this.record(true); return; }
      if (k === "pen" && !b.t) patch.t = "Pen";
      if (k === "snap" && !b.t) patch.t = "Shapes";
      if (k === "clear" && !b.t) patch.t = "Clear";
      if (k === "trace" && !b.t) patch.t = "Image";
      if (k === "light" && !b.t) patch.t = "Light";
      if (k === "mask" && !b.t) patch.t = "Invert";
      if (k === "none") patch.t = "";
      this.edit(patch);
    };
    $("#peRecord").onclick = () => this.record(!this.recording);
    window.addEventListener("keydown", e => this.onKey(e), true);
    // a click anywhere but a Record button cancels recording
    window.addEventListener("mousedown", e => {
      if (this.recording && !(e.target.closest && e.target.closest("[data-rec], #peRecord, #rotRecord"))) this.record(false);
    }, true);
    $("#rotRecord").onclick = () => this.recordRotate();
    window.addEventListener("keyup", e => this.onKey(e), true);
    this.initProfiles();
    for (const b of $$("#pmSide button")) b.onclick = () => this.editSide(b.dataset.v);
    $("#pmReset").onclick = () => {
      this.btns = JSON.parse(JSON.stringify(this.defaults()));
      this.save();
      toast(`${this.side === "right" ? "Right" : "Left"} panel buttons back to the defaults.`);
    };
  },
};
Panel.init();

// ------------------------------------------------------------------ the Tablet screen picture

// What the app tells the tablet screen to show, drawn from the same settings with the same
// numbers as companion_qml.cpp (view pixels as the tablet sits), scaled to fit: paper, tracing
// image, mask, active area, mask strip and side panel. It doesn't copy your strokes, and it shows
// the page as set even with no tablet connected. Drag the tracing image or the mask to place it.
const Scr = {
  HEAD: 190, ROWS: 8, PROF_Y: 94, PROF_H: 72,
  img: null, imgKey: null, thumbs: {}, thumbSig: null, tthumbs: {}, tthumbSig: null, thumbMade: null,
  drag: "trace", live: null,  // live = {x, y, s}: the tracing image while it is dragged or zoomed
  sheet: false,               // showing the gestures sheet (click Finger gestures in the picture)
  F: '"Noto Sans", "Segoe UI", system-ui, sans-serif',

  layout() {  // as companion_qml.cpp: a side's panels (shortcuts, mask, tracing image) share its corner and its place
    const [VW, VH] = Hybrid.on() && Hybrid.turned() ? [S.view[1], S.view[0]] : S.view;  // hybrid upright: drawn as held
    const c = S.cfg, cal = !!S.calibrating, P = S.panel_px, T = S.tab_px;
    const onL = !cal && (c.panel === "left" || c.panel === "both"), onR = !cal && (c.panel === "right" || c.panel === "both");
    const openL = c.panel_open !== false, openR = c.panel_open_right !== false;
    const maskOn = !cal && c.mask_panel !== false && (c.masks || []).length > 0, maskSide = c.mask_side === "left" ? "left" : "right";
    const traceOn = !cal && c.trace_panel !== false && (c.traces || []).length > 0, traceSide = c.trace_side === "left" ? "left" : "right";
    const show = { keys: c.panel_show || "always", mask: c.mask_show || "always", trace: c.trace_show || "always" };
    const fingers = { keys: !!c.panel_fingers, mask: !!c.mask_fingers, trace: !!c.trace_fingers };
    const isOpen = (k, s) => k === "keys" ? (s === "left" ? openL : openR) : k === "mask" ? !!c.mask_strip_open : !!c.trace_strip_open;
    const side = s => {
      const kinds = [(s === "left" ? onL : onR) && "keys", maskOn && maskSide === s && "mask", traceOn && traceSide === s && "trace"].filter(Boolean);
      const open = kinds.find(k => isOpen(k, s)) || "";
      // Finger tap only: the panel keeps nothing from the pen, it draws through
      return { kinds, open, res: open && !fingers[open] ? P : 0 };
    };
    const sides = { left: side("left"), right: side("right") };
    return { VW, VH, T, P, cal, onL, onR, openL, openR, sides, show, panelOn: onL || onR,
             wL: sides.left.open === "keys" ? P : 0, wR: sides.right.open === "keys" ? P : 0,
             main: onL ? "left" : onR ? "right" : "",
             resL: sides.left.res, resR: sides.right.res, paperX: sides.left.res, paperW: VW - sides.left.res - sides.right.res };
  },
  area(L) {  // core.effective_area: the panels and the open strip keep the pen out
    const a = [...S.cfg.area];
    a[0] = Math.max(a[0], L.resL / L.VW); a[2] = Math.min(a[2], 1 - L.resR / L.VW);
    return a[2] - a[0] < 0.1 ? [...S.cfg.area] : a;
  },
  trace() {
    const c = S.cfg;
    return this.live || { x: +c.trace_x || 0, y: +c.trace_y || 0, s: +c.trace_scale || 1 };
  },
  // the images: fetched again only when the file or a mask changes
  load() {
    if (S.trace_key !== this.imgKey) {
      const key = this.imgKey = S.trace_key;
      this.img = null;
      if (key) api().trace_image().then(url => {
        if (!url || this.imgKey !== key) return;
        const im = new Image();
        im.onload = () => { if (this.imgKey === key) { this.img = im; this.draw(); if (view === "panel") Panel.draw(); } };
        im.src = url;
      });
    }
    const tv = S.trace_thumb_vers || {}, tsig = JSON.stringify(tv);
    if (tsig !== this.tthumbSig) {
      this.tthumbSig = tsig;
      if (Object.values(tv).some(Boolean)) api().trace_thumbs().then(m => {
        for (const [id, url] of Object.entries(m || {})) {
          const im = new Image();
          im.onload = () => { this.tthumbs[id] = im; this.draw(); if (view === "panel") Panel.draw(); };
          im.src = url;
        }
      });
    }
    // the shown image has no thumbnail for the tablet's panel yet: draw one here and hand it over
    const ta = S.cfg.trace_active;
    if (ta && this.img && tv[ta] === 0 && this.thumbMade !== ta + "|" + this.imgKey) {
      this.thumbMade = ta + "|" + this.imgKey;
      const f = Math.min(1, 266 / Math.max(this.img.width, this.img.height)), cv = document.createElement("canvas");
      cv.width = Math.max(1, Math.round(this.img.width * f)); cv.height = Math.max(1, Math.round(this.img.height * f));
      const x = cv.getContext("2d");
      x.fillStyle = "#fff"; x.fillRect(0, 0, cv.width, cv.height); x.drawImage(this.img, 0, 0, cv.width, cv.height);
      api().set_trace_thumb(ta, cv.toDataURL("image/png")).then(refresh);
    }
    const sig = JSON.stringify(S.mask_vers || {});
    if (sig !== this.thumbSig && (S.cfg.masks || []).length) {
      this.thumbSig = sig;
      api().mask_thumbs().then(m => {
        for (const [id, url] of Object.entries(m || {})) {
          const im = new Image();
          im.onload = () => { this.thumbs[id] = im; this.draw(); if (view === "panel") Panel.draw(); };
          im.src = url;
        }
      });
    }
  },

  draw() {
    const cv = $("#scrPreview");
    if (!S || !S.view || !cv.offsetParent) return;
    this.load();
    const g = this.paint(cv);
    Object.assign(this, g);
    statics[cv.id] = g.ctx.getImageData(0, 0, cv.width, cv.height);
    if (LIVE.pen || LIVE.touch) drawLive();  // the pen back on top straight away
    this.note(g.L);
  },
  // The same picture on another canvas (Panel & gestures), leaving Home's geometry and move mode alone.
  drawTo(cv, zoom) {
    if (!S || !S.view || !cv.offsetParent) return null;
    this.load();
    const keep = { k: this.k, ox: this.ox, oy: this.oy, L: this.L, drag: this.drag, sheet: this.sheet, zoom: this.zoom };
    this.drag = null; this.sheet = false; this.zoom = zoom || null;
    const g = this.paint(cv);
    Object.assign(this, keep);
    return g;
  },
  paint(cv) {
    const [ctx, w, h] = fitCanvas(cv), L = this.layout(), pad = 16;
    let k = Math.min((w - 2 * pad) / L.VW, (h - 2 * pad) / L.VH);
    let ox = (w - L.VW * k) / 2, oy = (h - L.VH * k) / 2;
    const z = this.zoom && this.zoom(w, h, L, k);  // Panel & gestures: close up on the panel being edited
    if (z) ({ k, ox, oy } = z);
    this.k = k;  // page() sizes hairlines by it
    ctx.clearRect(0, 0, w, h);
    roundRect(ctx, ox - 14, oy - 14, L.VW * k + 28, L.VH * k + 28, 14);
    ctx.fillStyle = C.body; ctx.fill(); ctx.strokeStyle = C.frame; ctx.lineWidth = 1; ctx.stroke();
    ctx.save();
    ctx.translate(ox, oy); ctx.scale(k, k);
    ctx.beginPath(); ctx.rect(0, 0, L.VW, L.VH); ctx.clip();
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, L.VW, L.VH);
    if (L.cal) this.targets(ctx, L);
    else if (Hybrid.on()) Hybrid.draw(ctx, { x: 0, y: 0, w: L.VW, h: L.VH });
    else this.page(ctx, L);
    ctx.restore();
    return { ctx, k, ox, oy, L };
  },
  frame() {  // the screen in canvas pixels, for the live pen
    return this.L ? { x: this.ox, y: this.oy, w: this.L.VW * this.k, h: this.L.VH * this.k } : null;
  },

  page(ctx, L) {
    const c = S.cfg, hair = Math.max(1, 0.8 / this.k);  // 1 px lines stay visible at this scale
    // under the ink: tracing image, paper, mask, only on the drawing area
    ctx.save();
    ctx.beginPath(); ctx.rect(L.paperX, 0, L.paperW, L.VH); ctx.clip();
    ctx.translate(L.paperX, 0);
    if (this.img && c.trace_file) {
      const t = this.trace(), bw = Math.max(1, L.VW * t.s), bh = Math.max(1, L.VH * t.s);
      const bx = (L.paperW - bw) / 2 + t.x, by = (L.VH - bh) / 2 + t.y;
      const f = Math.min(bw / this.img.width, bh / this.img.height), iw = this.img.width * f, ih = this.img.height * f;
      ctx.globalAlpha = +c.trace_opacity; ctx.imageSmoothingEnabled = true;
      ctx.drawImage(this.img, bx + (bw - iw) / 2, by + (bh - ih) / 2, iw, ih);
      ctx.globalAlpha = 1;
    }
    this.paper(ctx, L.paperW, L.VH, hair);
    if (c.mask_on && c.mask_active) {
      const m = maskLayer(0.6);
      if (m) { ctx.imageSmoothingEnabled = true; ctx.drawImage(m, -L.paperX, 0, L.VW, L.VH); }
      const src = maskSource();
      if (src && this.mode() === "mask") {  // where the mask's image reaches, so it can be found and moved
        const r = maskRect(src, L.VW, L.VH);
        ctx.save(); ctx.setLineDash([18, 12]); ctx.lineWidth = Math.max(3, 2 / this.k); ctx.strokeStyle = "#c08a2e";
        ctx.strokeRect(r.x - L.paperX, r.y, r.w, r.h); ctx.restore();
      }
    }
    if (c.trace_adjust && c.trace_file) {
      ctx.strokeStyle = "#000"; ctx.lineWidth = 6; ctx.strokeRect(9, 9, L.paperW - 18, L.VH - 18);
      ctx.font = `bold 26px ${this.F}`;
      const l1 = "Moving the image: 1 finger drags, 2 fingers zoom", l2 = "Tap here when done";
      const tw = Math.max(ctx.measureText(l1).width, ctx.measureText(l2).width) + 40;
      ctx.fillStyle = "#000"; roundRect(ctx, (L.paperW - tw) / 2, 30, tw, 88, 12); ctx.fill();
      ctx.fillStyle = "#fff"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(l1, L.paperW / 2, 58); ctx.fillText(l2, L.paperW / 2, 90);
      ctx.textAlign = "start"; ctx.textBaseline = "alphabetic";
    }
    ctx.restore();
    // the active area's frame
    const a = this.area(L);
    ctx.strokeStyle = "#000"; ctx.lineWidth = Math.max(2, hair);
    ctx.strokeRect(a[0] * L.VW + 1, a[1] * L.VH + 1, (a[2] - a[0]) * L.VW - 2, (a[3] - a[1]) * L.VH - 2);
    if (this.sheet) this.gestureSheet(ctx, L);
    for (const side of ["left", "right"]) {
      const open = L.sides[side].open;
      if (open === "keys") this.panel(ctx, L, side);
      else if (open) this.listPanel(ctx, L, side, open);
      this.tabs(ctx, L, side);
    }
    if (!L.panelOn) {
      ctx.fillStyle = "#000"; ctx.font = `26px ${this.F}`; ctx.textBaseline = "top";
      ctx.fillText("Connected to PC    (power button: back to notebooks)", 30 + L.paperX, 20);
      ctx.textBaseline = "alphabetic";
    }
  },

  paper(ctx, W, H, hair) {
    const kind = S.cfg.paper || "plain";
    if (kind === "plain") return;
    const step = Math.max(12, Math.round(+(S.cfg.paper_mm || 5) * S.model.px_per_mm * 10) / 10);
    ctx.fillStyle = "#000";
    if (kind === "dots" || kind === "cross") {
      const cols = Math.floor(W / step) + 1, rows = Math.floor(H / step) + 1, d = Math.max(4, hair * 1.5);
      for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {
        const x = i * step, y = j * step;
        if (kind === "dots") ctx.fillRect(x - d / 2, y - d / 2, d, d);
        else { ctx.fillRect(x - 7, y - Math.max(1, hair / 2), 14, Math.max(2, hair)); ctx.fillRect(x - Math.max(1, hair / 2), y - 7, Math.max(2, hair), 14); }
      }
      return;
    }
    const sets = { lined: [[0, step, 2]], squared: [[0, step, 1], [90, step, 1]],
      blueprint: [[0, step, 1], [90, step, 1], [0, step * 5, 3], [90, step * 5, 3]],
      isometric: [[0, step * 0.866, 1], [60, step * 0.866, 1], [120, step * 0.866, 1]] }[kind] || [];
    const diag = Math.ceil(Math.sqrt(W * W + H * H) / step + 2) * step;
    for (const [ang, sp, th] of sets) {
      ctx.save();
      ctx.translate(W / 2, H / 2); ctx.rotate(ang * Math.PI / 180);
      for (let i = 0, n = Math.floor(diag / sp) + 1; i < n; i++) ctx.fillRect(-diag / 2, -diag / 2 + i * sp, diag, Math.max(th, hair));
      ctx.restore();
    }
  },

  // a box with a black border, the companion's Rectangle { radius; border.width: 3 }
  box(ctx, x, y, w, h, r, fill, bw = 3) {
    roundRect(ctx, x + bw / 2, y + bw / 2, w - bw, h - bw, r);
    ctx.fillStyle = fill; ctx.fill(); ctx.strokeStyle = "#000"; ctx.lineWidth = bw; ctx.stroke();
  },
  // Text.HorizontalFit: shrink to the width, down to a minimum
  text(ctx, t, x, y, maxW, size, min, bold, col, align = "center") {
    ctx.font = `${bold ? "bold " : ""}${size}px ${this.F}`;
    const tw = ctx.measureText(t).width;
    if (tw > maxW) ctx.font = `${bold ? "bold " : ""}${Math.max(min, size * maxW / tw)}px ${this.F}`;
    ctx.fillStyle = col; ctx.textAlign = align; ctx.textBaseline = "middle";
    ctx.fillText(t, x, y, maxW);
    ctx.textAlign = "start"; ctx.textBaseline = "alphabetic";
  },
  // Text with wrapMode: Text.Wrap, centred lines from the top
  wrap(ctx, t, cx, y, maxW, size) {
    ctx.font = `${size}px ${this.F}`; ctx.fillStyle = "#000"; ctx.textAlign = "center"; ctx.textBaseline = "top";
    let line = "";
    for (const word of t.split(" ")) {
      const next = line ? line + " " + word : word;
      if (line && ctx.measureText(next).width > maxW) { ctx.fillText(line, cx, y); y += size * 1.25; line = word; }
      else line = next;
    }
    ctx.fillText(line, cx, y);
    ctx.textAlign = "start"; ctx.textBaseline = "alphabetic";
  },
  triangle(ctx, cx, cy, w, h, left) {
    ctx.beginPath();
    if (left) { ctx.moveTo(cx + w / 2, cy - h / 2); ctx.lineTo(cx - w / 2, cy); ctx.lineTo(cx + w / 2, cy + h / 2); }
    else { ctx.moveTo(cx - w / 2, cy - h / 2); ctx.lineTo(cx + w / 2, cy); ctx.lineTo(cx - w / 2, cy + h / 2); }
    ctx.closePath(); ctx.fill();
  },

  panel(ctx, L, side) {
    const c = S.cfg, W = L.P, VH = L.VH, T = L.T, right = side === "right", main = side === L.main;
    ctx.save();
    ctx.translate(right ? L.VW - W : 0, 0);
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, W, VH);
    ctx.fillStyle = "#000"; ctx.fillRect(right ? 0 : W - 3, 0, 3, VH);
    // profile row: < name >
    const profs = c.panel_profiles || [], many = profs.length > 1, name = (profs[c.panel_profile] || {}).name || "";
    this.box(ctx, 16, this.PROF_Y, W - 32, this.PROF_H, 14, "#fff");
    const px = many ? 56 : 12;
    this.text(ctx, name, W / 2, this.PROF_Y + this.PROF_H / 2, W - 32 - 2 * px, 26, 14, true, "#000");
    if (many) {
      ctx.fillStyle = "#000";
      this.triangle(ctx, 16 + 16 + 11, this.PROF_Y + this.PROF_H / 2, 22, 30, true);
      this.triangle(ctx, W - 16 - 16 - 11, this.PROF_Y + this.PROF_H / 2, 22, 30, false);
    }
    // buttons
    const btns = (right ? c.panel_buttons_right : c.panel_buttons) || [], geo = btnGeo(L, side), cw = geo.cw, ch = geo.ch;
    if (geo.narrow) { ctx.save(); ctx.beginPath(); ctx.rect(0, geo.top, W, geo.area); ctx.clip(); }
    btns.forEach((b, i) => {
      if (!b || b.kind === "none" || noLight(b)) return;
      const r = btnRect(geo, i, side);
      if (!r) return;
      const on = (b.kind === "pen" && S.output) || (b.kind === "snap" && c.snap) || (b.kind === "trace" && c.trace_adjust)
        || (b.kind === "light" && S.light >= 100) || (b.kind === "mask" && c.mask_invert);
      const x = r.x + 8, y = r.y + 8, bw = cw - 16, bh = ch - 16;
      this.box(ctx, x, y, bw, bh, 14, on ? "#000" : "#fff");
      const fg = on ? "#fff" : "#000", sub = Panel.sub(b);
      this.text(ctx, b.t, x + bw / 2, y + bh / 2 - (sub ? 13 : 0), bw - 12, 28, 16, true, fg);
      if (sub) this.text(ctx, sub, x + bw / 2, y + bh / 2 + 17, bw - 12, 18, 12, false, fg);
    });
    if (geo.narrow) {
      ctx.restore();
      this.scrollBar(ctx, right ? W - 7 : 3, geo.top, geo.area, btns.length * ch, PScroll[side]);
    }
    // foot of the main panel: the gestures button and the light bar
    if (main) {
      const gy = VH - foot() + 24;
      if (c.gestures !== false) {
        this.box(ctx, 16, gy, W - 32, 72, 14, this.sheet ? "#000" : "#fff");
        if (geo.narrow) {
          fingerDots(ctx, W / 2 - 28, gy + 36 - 28, this.sheet ? "#fff" : "#000");
        } else this.text(ctx, "Finger gestures", W / 2, gy + 36, W - 52, 24, 14, true, this.sheet ? "#fff" : "#000");
      }
      if (lightShown()) lightBar(ctx, 16, VH - 92, W - 32, this.F);
    }
    ctx.restore();
  },
  scrollBar(ctx, x, top, shown, total, at) {  // narrow panels: where the list is scrolled to
    if (total <= shown) return;
    ctx.fillStyle = "#000";
    roundRect(ctx, x, top + (at || 0) / total * shown, 4, Math.max(24, shown * shown / total), 2); ctx.fill();
  },
  gestureBtn(L) {  // where "Finger gestures" sits, in view pixels
    return { x: (L.main === "right" ? L.VW - L.P : 0) + 16, y: L.VH - foot() + 24, w: L.P - 32, h: 72 };
  },

  gestureSheet(ctx, L) {
    const rows = S.gesture_list || [], areaX = L.paperX, areaW = L.paperW;
    const w = Math.min(areaW - 80, 960), h = 32 + 24 + 18 + rows.length * 62 + 22 + 26 + 32;
    const x = areaX + (areaW - w) / 2, y = Math.max(40, (L.VH - h) / 2);
    this.box(ctx, x, y, w, h, 18, "#fff", 4);
    ctx.fillStyle = "#000"; ctx.font = `bold 24px ${this.F}`; ctx.letterSpacing = "4px"; ctx.textBaseline = "top";
    ctx.fillText("FINGER GESTURES", x + 40, y + 32); ctx.letterSpacing = "0px";
    let ry = y + 32 + 24 + 18;
    for (const [g, act] of rows) {
      ctx.fillStyle = "#000"; ctx.fillRect(x + 40, ry, w - 80, 2);
      ctx.textBaseline = "middle";
      ctx.font = `bold 28px ${this.F}`; ctx.fillText(g, x + 40, ry + 32, (w - 80) * 0.48);
      ctx.font = `28px ${this.F}`; ctx.fillText(act, x + 40 + (w - 80) * 0.5, ry + 32, (w - 80) * 0.5);
      ry += 62;
    }
    ctx.font = `22px ${this.F}`; ctx.textBaseline = "top"; ctx.fillText("Tap anywhere to close", x + 40, ry + 22);
    ctx.textBaseline = "alphabetic";
  },

  // the open mask or tracing image panel: two buttons, the pictures two across, the paper under the masks
  listGeo(L, kind) {
    const narrow = narrowPanels(), tw = narrow ? L.P - 24 : (L.P - 36) / 2, thumbH = tw * L.VH / L.VW, tileH = thumbH + 46, paperY = L.VH - 24 - 110;
    // narrow (the Move): one across, Invert / Move over None, the pictures scroll
    return { narrow, tw, thumbH, tileH, paperY, top: narrow ? 260 : 180, bottom: kind === "mask" ? paperY - 10 : L.VH - 10 };
  },
  listPanel(ctx, L, side, kind) {
    const c = S.cfg, W = L.P, VH = L.VH, right = side === "right", isMask = kind === "mask", g = this.listGeo(L, kind);
    const list = (isMask ? c.masks : c.traces) || [], active = (isMask ? c.mask_active : c.trace_active) || "";
    const first = isMask ? !!c.mask_invert : !!c.trace_adjust;
    ctx.save();
    ctx.translate(right ? L.VW - W : 0, 0);
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, W, VH);
    ctx.fillStyle = "#000"; ctx.fillRect(right ? 0 : W - 3, 0, 3, VH);
    this.box(ctx, 12, 96, g.tw, 70, 12, first ? "#000" : "#fff");
    this.text(ctx, isMask ? "Invert" : "Move", 12 + g.tw / 2, 131, g.tw - 16, 24, 16, true, first ? "#fff" : "#000");
    const nx = g.narrow ? 12 : 24 + g.tw, ny = g.narrow ? 176 : 96;
    this.box(ctx, nx, ny, g.tw, 70, 12, !active ? "#000" : "#fff");
    this.text(ctx, "None", nx + g.tw / 2, ny + 35, g.tw - 16, 24, 16, true, !active ? "#fff" : "#000");
    if (g.narrow) { ctx.save(); ctx.beginPath(); ctx.rect(0, g.top, W, g.bottom - g.top); ctx.clip(); }
    list.forEach((m, i) => {
      const x = g.narrow ? 12 : 12 + (i % 2) * (g.tw + 12), on = m.id === active;
      const y = g.narrow ? g.top + i * (g.tileH + 10) - (PScroll[kind] || 0) : g.top + Math.floor(i / 2) * (g.tileH + 10);
      if (g.narrow ? y + g.tileH < g.top || y > g.bottom : y + g.tileH > g.bottom) return;
      ctx.fillStyle = "#fff"; ctx.fillRect(x, y, g.tw, g.thumbH);
      const bw = on ? 7 : 2;
      ctx.strokeStyle = "#000"; ctx.lineWidth = bw; ctx.strokeRect(x + bw / 2, y + bw / 2, g.tw - bw, g.thumbH - bw);
      const th = (isMask ? this.thumbs : this.tthumbs)[m.id];
      if (th && isMask) ctx.drawImage(th, x + 4, y + 4, g.tw - 8, g.thumbH - 8);
      else if (th) {  // Image.PreserveAspectFit
        const f = Math.min((g.tw - 8) / th.width, (g.thumbH - 8) / th.height), iw = th.width * f, ih = th.height * f;
        ctx.drawImage(th, x + (g.tw - iw) / 2, y + (g.thumbH - ih) / 2, iw, ih);
      }
      ctx.fillStyle = on ? "#000" : "#fff"; roundRect(ctx, x, y + g.thumbH + 4, g.tw, 38, 8); ctx.fill();
      let name = m.name;  // Text.ElideRight
      ctx.font = `bold 20px ${this.F}`;
      while (name.length > 1 && ctx.measureText(name).width > g.tw - 8) name = name.slice(0, -2) + "…";
      this.text(ctx, name, x + g.tw / 2, y + g.thumbH + 23, g.tw - 8, 20, 20, true, on ? "#fff" : "#000");
    });
    if (g.narrow) {
      ctx.restore();
      this.scrollBar(ctx, right ? W - 7 : 3, g.top, g.bottom - g.top, list.length * (g.tileH + 10), PScroll[kind]);
    }
    if (isMask) {  // the paper selector at its foot, as the tablet draws it
      const names = { plain: "Plain", lined: "Lined", squared: "Squared", dots: "Dots", cross: "Crosses", blueprint: "Blueprint", isometric: "Isometric" };
      const paperY = g.paperY;
      this.box(ctx, 12, paperY, W - 24, 110, 12, "#fff");
      ctx.font = `bold 17px ${this.F}`; ctx.letterSpacing = "2px"; ctx.textAlign = "center"; ctx.textBaseline = "top"; ctx.fillStyle = "#000";
      ctx.fillText("PAPER", W / 2, paperY + 12);
      ctx.letterSpacing = "0px"; ctx.font = `26px ${this.F}`;
      ctx.textAlign = "start"; ctx.fillText("◀", 22, paperY + 48);
      ctx.textAlign = "end"; ctx.fillText("▶", W - 22, paperY + 48);
      ctx.textAlign = "start"; ctx.textBaseline = "alphabetic";
      this.text(ctx, names[c.paper] || c.paper, W / 2, paperY + 66, W - 104, 23, 14, true, "#000");
    }
    ctx.restore();
  },
  tabX(L, side, i) { return side === "right" ? L.VW - (i + 1) * L.T : i * L.T; },
  // a side's corner tabs, one per kind of panel there, black while its panel is open
  tabs(ctx, L, side) {
    const T = L.T, sd = L.sides[side];
    sd.kinds.forEach((kind, i) => {
      const x = this.tabX(L, side, i), on = sd.open === kind, fg = on ? "#fff" : "#000", cx = x + T / 2, cy = T / 2;
      if (kind !== "keys") this.box(ctx, x + 6, 6, T - 12, T - 12, 26, on ? "#000" : "#fff");
      ctx.fillStyle = fg; ctx.strokeStyle = fg; ctx.lineWidth = 3;
      if (kind === "keys") {  // no box (Ted): four outlined keys, filled while the panel is open
        ctx.fillStyle = on ? "#000" : "#fff"; ctx.strokeStyle = "#000"; ctx.lineWidth = 2.4;
        for (let k = 0; k < 4; k++) { roundRect(ctx, cx - 19 + (k % 2) * 22, cy - 19 + Math.floor(k / 2) * 22, 16, 16, 3); ctx.fill(); ctx.stroke(); }
      } else if (kind === "mask") {
        ctx.strokeRect(cx - 17.5, cy - 17.5, 35, 35); ctx.fillRect(cx - 16, cy - 16, 16, 32);
      } else {
        ctx.strokeRect(cx - 20.5, cy - 15.5, 41, 31);
        ctx.beginPath(); ctx.moveTo(cx - 15, cy + 11); ctx.lineTo(cx - 3, cy - 5); ctx.lineTo(cx + 9, cy + 11); ctx.closePath(); ctx.fill();
        ctx.fillRect(cx + 8, cy - 10, 7, 7);
      }
    });
  },

  targets(ctx, L) {  // calibrating: 9 crosshairs, 10% in, the next one ringed
    const next = S.calibrating ? S.calibrating.number : 0;
    ctx.fillStyle = "#000"; ctx.strokeStyle = "#000";
    for (let i = 0; i < 9; i++) {
      const x = [0.1, 0.5, 0.9][i % 3] * L.VW, y = [0.1, 0.5, 0.9][Math.floor(i / 3)] * L.VH, hot = next === i + 1;
      ctx.fillRect(x - 40, y - 1.5, 80, 3); ctx.fillRect(x - 1.5, y - 40, 3, 80);
      ctx.lineWidth = 2; ctx.strokeRect(x - 13, y - 13, 26, 26);
      if (hot) { ctx.lineWidth = 6; ctx.beginPath(); ctx.arc(x, y, 31, 0, Math.PI * 2); ctx.stroke(); }
      ctx.font = `${hot ? "bold " : ""}${hot ? 44 : 30}px ${this.F}`; ctx.textBaseline = "top";
      ctx.fillText(String(i + 1), x + 22, y > L.VH * 0.6 ? y - 60 : y + 22);
    }
    ctx.font = `34px ${this.F}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(next ? `Tap the centre of crosshair ${next}` : "Calibration targets", L.VW / 2, L.VH * 0.7);
    ctx.textAlign = "start"; ctx.textBaseline = "alphabetic";
  },

  note(L) {
    const img = !!S.cfg.trace_file, mask = !!S.cfg.mask_active;
    $("#scrHint").textContent = this.mode() ? `Moving the ${this.mode() === "mask" ? "mask" : "image"}: drag, wheel or pinch` : "";
    $("#scrHead").hidden = !this.mode();
    $("#traceMove").disabled = !img; $("#maskMove").disabled = !mask;
    $("#traceMove").classList.toggle("on", this.mode() === "trace");
    $("#maskMove").classList.toggle("on", this.mode() === "mask");
  },

  // the Move's narrow panels: the wheel over one scrolls it, as a finger drag does on the tablet
  wheelPanelAt(g, p, dy) {  // the same on another picture (Panel & gestures)
    const keep = this.L;
    this.L = g.L;
    const r = this.wheelPanel(p, dy);
    this.L = keep;
    return r;
  },
  wheelPanel([x, y], dy) {
    const L = this.L;
    if (!L || !narrowPanels()) return false;
    for (const side of ["left", "right"]) {
      const open = L.sides[side].open, dx = side === "right" ? L.VW - x : x;
      if (!open || dx < 0 || dx >= L.P) continue;
      if (open === "keys") {
        const geo = btnGeo(L, side), n = ((side === "right" ? S.cfg.panel_buttons_right : S.cfg.panel_buttons) || []).length;
        return scrollPanel(side, dy, n * geo.ch, geo.area);
      }
      const g = this.listGeo(L, open), n = ((open === "mask" ? S.cfg.masks : S.cfg.traces) || []).length;
      return scrollPanel(open, dy, n * (g.tileH + 10), g.bottom - g.top);
    }
    return false;
  },
  // view pixels under the mouse
  at(e) {
    const r = $("#scrPreview").getBoundingClientRect();
    return [(e.clientX - r.left - this.ox) / this.k, (e.clientY - r.top - this.oy) / this.k];
  },
  init() {
    const cv = $("#scrPreview");
    let start = null, t0 = null, m0 = null, wheelT = 0;
    const onPaper = ([x, y]) => this.L && x >= this.L.paperX && x < this.L.paperX + this.L.paperW && y >= 0 && y < this.L.VH;
    const onBtn = ([x, y]) => {
      if (!this.L || !this.L.main || !(this.L.main === "left" ? this.L.wL : this.L.wR) || S.cfg.gestures === false) return false;
      const b = this.gestureBtn(this.L);
      return x >= b.x && x < b.x + b.w && y >= b.y && y < b.y + b.h;
    };
    cv.addEventListener("mousemove", e => {
      if (start) return;
      const p = this.at(e);
      cv.style.cursor = onBtn(p) || this.hit(p) ? "pointer" : onPaper(p) && this.mode() ? "move" : "default";
    });
    cv.addEventListener("mousedown", e => {
      const p = this.at(e);
      if (onBtn(p)) { this.sheet = !this.sheet; this.draw(); return; }
      if (this.sheet) { this.sheet = false; this.draw(); return; }  // as on the tablet: a tap closes it
      const hit = this.hit(p);
      if (hit) { e.preventDefault(); hit(); return; }
      if (!onPaper(p)) return;
      if (this.mode() === "mask") {
        const s = maskSource();
        if (!s) return;
        start = p; m0 = [s.ox, s.oy];
      } else if (this.mode() === "trace") { start = p; t0 = this.trace(); }
    });
    window.addEventListener("mousemove", e => {
      if (!start) return;
      const p = this.at(e), dx = p[0] - start[0], dy = p[1] - start[1];
      if (this.mode() === "mask") {
        const s = maskSource();
        if (s) { s.ox = m0[0] + dx / this.L.VW; s.oy = m0[1] + dy / this.L.VH; }
      } else this.live = { x: t0.x + dx, y: t0.y + dy, s: t0.s };
      this.draw();
    });
    window.addEventListener("mouseup", e => {
      if (!start) return;
      const p = this.at(e), moved = Math.abs(p[0] - start[0]) + Math.abs(p[1] - start[1]) > 2;
      start = null;
      if (!moved) { this.live = null; return; }
      if (this.mode() === "mask") maskCommit(); else this.commit();
    });
    cv.addEventListener("wheel", e => {
      if (this.wheelPanel(this.at(e), e.deltaY)) { e.preventDefault(); return; }
      if (!onPaper(this.at(e)) || !this.mode()) return;  // otherwise the wheel scrolls the page
      // a touchpad pinch arrives as a wheel with Ctrl held, in much smaller steps than a mouse wheel
      const z = Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.00095));
      if (this.mode() === "mask") {
        const s = maskSource();
        if (!s) { e.preventDefault(); return; }
        e.preventDefault();
        s.s = Math.min(20, Math.max(0.05, s.s * z));
        this.draw();
        clearTimeout(wheelT); wheelT = setTimeout(maskCommit, 400);
      } else {
        e.preventDefault();
        const t = this.trace();
        this.live = { x: t.x, y: t.y, s: Math.min(20, Math.max(0.05, t.s * z)) };
        this.draw();
        clearTimeout(wheelT); wheelT = setTimeout(() => this.commit(), 400);
      }
    }, { passive: false });
  },
  // A click on the picture's panel or mask strip does what a tap there does on the tablet. Keyboard
  // shortcut and hold buttons are left out: their keys would go to this window, not the drawing app.
  hit([x, y]) {
    const L = this.L, c = S && S.cfg;
    if (!L || !c || L.cal || x < 0 || y < 0 || x >= L.VW || y >= L.VH) return null;
    const act = a => () => api().tablet_action(a).then(refresh);
    const T = L.T, P = L.P;
    // the corner tabs, then an open mask or tracing image panel: its two buttons, a picture, the paper
    for (const side of ["left", "right"]) {
      const sd = L.sides[side], dx = side === "right" ? L.VW - x : x, slot = Math.floor(dx / T);
      if (y < T && slot < sd.kinds.length) {
        const kind = sd.kinds[slot], open = sd.open === kind ? 0 : 1;
        return act(kind === "keys" ? `panel ${side} ${open}` : kind === "mask" ? `maskstrip ${open}` : `tracestrip ${open}`);
      }
      if (!sd.open || sd.open === "keys" || dx >= P) continue;
      const kind = sd.open, isMask = kind === "mask", g = this.listGeo(L, kind);
      const px = side === "right" ? x - (L.VW - P) : x;
      let second = g.narrow ? y >= 176 && y < 246 : px >= P / 2;
      if (g.narrow && y >= 96 && y < 246) {
        if (y >= 166 && y < 176) return null;
        if (second) return act(isMask ? "maskpick none" : "tracepick none");
        return isMask ? act("maskinvert") : c.trace_active ? act("traceadjust") : null;
      }
      if (g.narrow) second = px >= P / 2;
      if (y >= 96 && y < 166) {
        if (second) return act(isMask ? "maskpick none" : "tracepick none");
        return isMask ? act("maskinvert") : c.trace_active ? act("traceadjust") : null;
      }
      if (isMask && y >= g.paperY && y < g.paperY + 110) {
        const k = Math.max(0, PAPERS.indexOf(c.paper)), n = PAPERS.length;
        return act("paper " + PAPERS[(k + (second ? 1 : n - 1)) % n]);
      }
      if (g.narrow) {
        if (y < g.top || y >= g.bottom) return null;
        const j = Math.floor((y - g.top + (PScroll[kind] || 0)) / (g.tileH + 10)), mm = ((isMask ? c.masks : c.traces) || [])[j];
        return mm && (y - g.top + (PScroll[kind] || 0)) - j * (g.tileH + 10) < g.tileH ? act((isMask ? "maskpick " : "tracepick ") + mm.id) : null;
      }
      const row = Math.floor((y - g.top) / (g.tileH + 10)), m = ((isMask ? c.masks : c.traces) || [])[row * 2 + (second ? 1 : 0)];
      if (m && y >= g.top && y - g.top - row * (g.tileH + 10) < g.tileH && g.top + row * (g.tileH + 10) + g.tileH <= g.bottom)
        return act((isMask ? "maskpick " : "tracepick ") + m.id);
      return null;
    }
    // an open panel: the profile arrows, its buttons, the light bar
    for (const side of ["left", "right"]) {
      const w = side === "left" ? L.wL : L.wR;
      if (!w) continue;
      const x0 = side === "right" ? L.VW - P : 0, px = x - x0;
      if (px < 0 || px >= P) continue;
      const profs = c.panel_profiles || [];
      if (profs.length > 1 && y >= this.PROF_Y && y < this.PROF_Y + this.PROF_H && (px < 16 + 56 || px >= P - 16 - 56))
        return act("profile " + (px < P / 2 ? "prev" : "next"));
      if (side === L.main && lightShown() && y >= L.VH - 92 && y < L.VH - 92 + 66) {
        const cw = (P - 32 - 36) / 10, i = Math.min(9, Math.max(0, Math.floor((px - 16) / (cw + 4))));
        return () => api().set_light((i + 1) * 10).then(refresh);
      }
      const i = btnIndexAt(btnGeo(L, side), px, y, side);
      if (i < 0 || i >= 16) return null;
      const b = ((side === "right" ? c.panel_buttons_right : c.panel_buttons) || [])[i];
      if (!b) return null;
      if (b.kind === "pen") return () => { S.output = !S.output; render(); api().set_output(S.output); };
      if (b.kind === "snap") return () => setKey("snap", !c.snap).then(refresh);
      if (b.kind === "clear") return () => { api().clear_ink(); Ink.clear(); };
      if (b.kind === "trace") return act("traceadjust");
      if (b.kind === "light") return lightShown() ? act("light") : null;
      if (b.kind === "mask") return act("maskinvert");
      return null;
    }
    return null;
  },
  // What a drag on the picture moves: the one whose Move button is on (and that is there), else nothing.
  drag: null,
  mode() {
    if (this.drag === "mask" && S.cfg.mask_active) return "mask";
    if (this.drag === "trace" && S.cfg.trace_file) return "trace";
    return null;
  },
  setDrag(v) {
    this.drag = v;
    this.note(this.L); this.draw();
  },
  toggleMove(v) { this.setDrag(this.mode() === v ? null : v); },
  async commit() {  // the tracing image's new place, to the settings and the tablet
    const t = this.live;
    if (!t) return;
    await setKey("trace_x", Math.round(t.x * 10) / 10);
    await setKey("trace_y", Math.round(t.y * 10) / 10);
    await setKey("trace_scale", Math.round(t.s * 10000) / 10000);
    this.live = null;
    refresh();
  },
};
Scr.init();

// ------------------------------------------------------------------ tracing image
async function pickTrace() {
  const path = await api().pick_trace_image();
  if (path) {
    Scr.setDrag("trace");
    toast("Image added. Drag it on the picture, or use Move on the tablet.");
  }
  refresh();
}
async function delTrace() {
  if (S.cfg.trace_active) await api().delete_trace(S.cfg.trace_active);
  refresh();
}
function renderTraces() {
  const ts = S.cfg.traces || [], cur = S.cfg.trace_active || "", sel = $("#traceSel"), nm = $("#traceNm");
  const sig = JSON.stringify(ts.map(t => [t.id, t.name]));
  if (sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    sel.innerHTML = `<option value="">None</option>` + ts.map(t => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join("");
  }
  if (document.activeElement !== sel) sel.value = cur;
  const t = ts.find(x => x.id === cur);
  if (document.activeElement !== nm) nm.value = t ? t.name : "";
  nm.disabled = !t; nm.dataset.tip = t ? t.file : "";
  $("#traceDel").disabled = !t;
}
$("#traceSel").onchange = e => api().pick_trace(e.target.value).then(refresh);
$("#traceNm").onchange = e => { if (S.cfg.trace_active && e.target.value.trim()) api().rename_trace(S.cfg.trace_active, e.target.value).then(refresh); };
async function resetTrace() {
  for (const [k, v] of [["trace_x", 0], ["trace_y", 0], ["trace_scale", 1]]) await setKey(k, v);
  refresh();
}

// the mask library: pick, name, add, delete (the tablet's strip switches between the same masks)
function renderMasks() {
  const ms = S.cfg.masks || [], cur = S.cfg.mask_active || "", list = $("#maskList");
  const sig = JSON.stringify([ms.map(m => [m.id, m.name]), cur]);
  if (list.dataset.sig !== sig) {
    list.dataset.sig = sig;
    list.innerHTML = [{ id: "", name: "None" }, ...ms].map(m =>
      `<div role="option" data-id="${esc(m.id)}" class="${m.id === cur ? "on" : ""}" aria-selected="${m.id === cur}">${esc(m.name)}</div>`).join("");
  }
  const m = ms.find(x => x.id === cur), name = $("#maskName");
  if (document.activeElement !== name) { name.value = m ? m.name : ""; name.readOnly = true; }
  $("#maskDel").disabled = !m;
}
// The mask field, as the profile field: a click opens the list, a double-click renames the mask in place.
const MaskCombo = {
  open(on = $("#maskList").hidden) {
    $("#maskList").hidden = !on;
    $("#maskChev").setAttribute("aria-expanded", on);
    if (on) for (const d of $$("#maskList div")) d.classList.toggle("hl", false);
  },
  async pick(id) {
    this.open(false);
    if (id === (S.cfg.mask_active || "")) return;
    await api().pick_mask(id); maskSrc = null;
    if (id) Scr.setDrag("mask");
    refresh();
  },
};
$("#maskChev").onclick = e => { e.stopPropagation(); MaskCombo.open(); };
$("#maskList").onclick = e => { const d = e.target.closest("[data-id]"); if (d) MaskCombo.pick(d.dataset.id); };
$("#maskName").onclick = e => { if (e.target.readOnly) { e.stopPropagation(); MaskCombo.open(); } };
$("#maskName").ondblclick = e => {
  if (!S.cfg.mask_active) return;  // None: nothing to rename
  MaskCombo.open(false); e.target.readOnly = false; e.target.focus(); e.target.select();
};
$("#maskName").onblur = e => { e.target.readOnly = true; };
$("#maskName").onkeydown = e => {
  if (e.key === "Enter") e.target.blur();
  else if (e.key === "Escape") { const m = (S.cfg.masks || []).find(x => x.id === S.cfg.mask_active); e.target.value = m ? m.name : ""; e.target.blur(); }
  else if (e.key === "ArrowDown" && e.altKey) { e.preventDefault(); MaskCombo.open(true); }
};
$("#maskName").onchange = async e => {
  const v = e.target.value.trim();
  if (S.cfg.mask_active && v) await api().rename_mask(S.cfg.mask_active, v);
  refresh();
};
document.addEventListener("click", e => { if (!e.target.closest("#maskCombo")) MaskCombo.open(false); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("#maskList").hidden) MaskCombo.open(false); });
{
  let armed = 0;
  $("#maskDel").onclick = async () => {  // two clicks, so a stray one can't lose a mask
    const b = $("#maskDel");
    if (Date.now() - armed > 3000) { armed = Date.now(); b.textContent = "Sure?"; setTimeout(() => b.textContent = "Delete", 3000); return; }
    armed = 0; b.textContent = "Delete";
    const m = (S.cfg.masks || []).find(x => x.id === S.cfg.mask_active);
    await api().delete_mask(S.cfg.mask_active); maskSrc = null; refresh();
    if (m) toast(`Deleted "${m.name}".`);
  };
}

$("#sbConn").onclick = () => (S.connected ? api().disconnect() : api().connect()).then(refresh);
$("#sbWifi").onchange = $("#setWifi").onchange = async e => {
  const r = await api().set_wifi(e.target.checked);
  if (r) toast(r.text);
  if (r && !r.ok) e.target.checked = !e.target.checked;
  refresh();
};
// Settings > Tablet > Forget: the second press within a few seconds does it (no dialog box)
$("#tabForget").onclick = async e => {
  const b = e.currentTarget;
  if (!b.classList.contains("rec")) {
    b.classList.add("rec"); b.textContent = "Forget this tablet?";
    clearTimeout(b._t);
    b._t = setTimeout(() => { b.classList.remove("rec"); b.textContent = "Forget"; }, 4000);
    return;
  }
  clearTimeout(b._t);
  b.classList.remove("rec"); b.textContent = "Forget"; b.disabled = true;
  try { const r = await api().forget_tablet(); if (r) toast(r.text); } finally { b.disabled = false; refresh(); }
};
async function maskInvert() {
  await setKey("mask_invert", !S.cfg.mask_invert);
  refresh();
}
async function maskCentre() {
  const src = maskSource();
  if (!src) return;
  src.s = 1; src.ox = src.oy = 0;
  await maskCommit(src);
}
async function maskOp(op) {
  await api().mask_op(op);
  maskSrc = null;  // reloads from the PC
  refresh();
}

// An image as the pen mask: greyscale luminance, fitted to fill the tablet screen as it sits (cover).
function maskFromImage(input) {
  const file = input.files && input.files[0];
  input.value = "";
  if (!file) return;
  const url = URL.createObjectURL(file);
  maskFromUrl(url, file.name.replace(/\.[^.]*$/, ""), "Mask added from " + file.name, () => URL.revokeObjectURL(url));
}
function maskFromUrl(url, name, done, after) {
  return new Promise(resolve => {
  const img = new Image();
  img.onload = async () => {
    if (after) after();
    // the image itself is kept with the mask (as a PNG, at most 2048 px), so it can be moved again later
    const k = Math.min(1, 2048 / Math.max(img.width, img.height)), c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(img.width * k)); c.height = Math.max(1, Math.round(img.height * k));
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    const id = await api().new_mask(name.slice(0, 24) || null);  // each image is a mask of its own
    await api().set_mask_source(c.toDataURL("image/png"));
    S.cfg.mask_active = id;
    maskSrc = { el: c, grid: false, s: 1, ox: 0, oy: 0, ver: null, id };
    await maskCommit(maskSrc);
    if (done) { toast(done + ". Drag it on the tablet picture to move it; the wheel zooms it."); Scr.setDrag("mask"); }
    resolve(id);
  };
  img.onerror = () => { if (after) after(); toast("That file isn't an image the app can read."); resolve(null); };
  img.src = url;
  });
}

// Sample masks that come with the app (web/masks, made by installer/make_sample_masks.py): a grid
// under the Samples button; a click adds that one to the library as if it were an image of yours.
// The pictures come from the PC side as data URLs: a canvas fed from a file:// image can't be read.
(() => {
  const btn = $("#maskSamples"), grid = $("#sampleGrid");
  const close = () => { grid.hidden = true; btn.setAttribute("aria-expanded", "false"); };
  btn.onclick = async () => {
    if (!grid.hidden) return close();
    if (!grid.children.length) {
      let list = null;
      try { list = await api().sample_masks(); } catch (e) { list = null; }
      if (!list) return toast("The sample masks are missing.");
      grid.innerHTML = `<button type="button" class="btn ghost samples-all" data-tip="Adds each sample that isn't in your masks yet">Add all</button>` +
        list.map(m => `<button type="button" data-id="${esc(m.id)}" data-name="${esc(m.name)}" title="${esc(m.name)}">
        <img src="masks/${esc(m.id)}.png" alt=""><span>${esc(m.name)}</span></button>`).join("");
      $(".samples-all", grid).onclick = async () => {
        close();
        const have = new Set((S.cfg.masks || []).map(m => m.name.toLowerCase())), prev = S.cfg.mask_active || "";
        const todo = list.filter(m => !have.has(m.name.toLowerCase()));
        if (!todo.length) return toast("All the samples are already in your masks.");
        for (const m of todo) {
          const url = await api().sample_mask(m.id);
          if (url) await maskFromUrl(url, m.name, "");
        }
        await api().pick_mask(prev); maskSrc = null; refresh();  // back to the mask in use before
        toast(`Added ${todo.length} sample mask${todo.length > 1 ? "s" : ""}.`);
      };
      for (const b of $$("button[data-id]", grid)) b.onclick = async () => {
        close();
        const url = await api().sample_mask(b.dataset.id);
        if (url) maskFromUrl(url, b.dataset.name, `Added the ${b.dataset.name} mask`);
      };
    }
    grid.hidden = false; btn.setAttribute("aria-expanded", "true");
  };
  document.addEventListener("mousedown", e => { if (!grid.hidden && !e.target.closest(".samples-wrap")) close(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") close(); });
})();

// Trail: 0.25-5 s, and one step past 5 s is "until cleared" (stored as 0, which the tablet keeps forever)
const TRAIL_MAX = 5250;
const trailToSlider = ms => ms ? Math.min(5000, ms) : TRAIL_MAX;
const trailText = ms => ms ? (ms / 1000).toFixed(ms % 1000 ? 2 : 0) + " s" : "Until cleared";
$("#trailR").addEventListener("input", e => {
  const v = +e.target.value, ms = v >= TRAIL_MAX ? 0 : v;
  paintRange(e.target);
  $("#trailV").textContent = trailText(ms);
  S.cfg.trail_ms = ms;
  clearTimeout(e.target._t);
  e.target._t = setTimeout(() => api().set("trail_ms", ms), 120);
});

// Tooltips: the page draws its own, a narrow upright box, instead of the browser's wide strip.
// A title set later (in markup built by script) is moved to data-tip on first hover.
const Tip = {
  el: null, at: null, timer: 0,
  show(t) {
    if (!this.el) { this.el = document.createElement("div"); this.el.className = "tip"; document.body.appendChild(this.el); }
    const r = t.getBoundingClientRect(), e = this.el;
    // words break only at spaces: "Wi-Fi", "F1-F12", "Ctrl+Z" never split across lines (Ted)
    // a tip with line breaks is set line by line, each on one line, and the box takes their width
    const lines = t.dataset.tip.includes("\n");
    e.classList.toggle("lines", lines); e.style.maxWidth = "";
    e.innerHTML = lines ? t.dataset.tip.split("\n").map(l => `<div>${esc(l)}</div>`).join("")
      : esc(t.dataset.tip).replace(/\S*[-+/]\S*/g, w => `<span class="nw">${w}</span>`);
    e.classList.add("on");
    // a word longer than the box (it never splits) widens the box instead of sticking out of it
    if (e.scrollWidth > e.clientWidth) e.style.maxWidth = Math.min(innerWidth - 16, e.scrollWidth + e.offsetWidth - e.clientWidth) + "px";
    const w = e.offsetWidth, h = e.offsetHeight, m = 8;
    let x = Math.min(Math.max(m, r.left), innerWidth - w - m), y = r.bottom + 6;
    if (y + h > innerHeight - m) y = r.top - h - 6;
    e.style.left = x + "px"; e.style.top = Math.max(m, y) + "px";
  },
  hide() { clearTimeout(this.timer); this.at = null; if (this.el) this.el.classList.remove("on"); },
};
document.addEventListener("mousemove", ev => {
  const t = ev.target.closest && ev.target.closest("[data-tip],[title]");
  if (t && t.hasAttribute("title")) { if (t.title) t.dataset.tip = t.title; t.removeAttribute("title"); }
  if (t === Tip.at) return;
  Tip.hide();
  if (!t || !t.dataset.tip) return;
  Tip.at = t; Tip.timer = setTimeout(() => Tip.at === t && t.isConnected && Tip.show(t), 450);
});
document.addEventListener("mousedown", () => Tip.hide());
// ...and on keyboard focus (Tab), for the control itself or the row that explains it
document.addEventListener("focusin", ev => {
  const el = ev.target;
  if (!el.matches || !el.matches(":focus-visible")) return;
  const t = el.closest("[data-tip]") || (el.closest(".opt, .field, .range-row") || document.createElement("i")).querySelector("[data-tip]");
  Tip.hide();
  if (!t || !t.dataset.tip) return;
  Tip.at = t; Tip.timer = setTimeout(() => Tip.at === t && t.isConnected && Tip.show(t), 450);
});
document.addEventListener("focusout", () => Tip.hide());
document.addEventListener("keydown", ev => { if (ev.key === "Escape") Tip.hide(); });

// Segmented controls: the chosen button carries aria-pressed, kept in step with its "on" class wherever that is set.
function segPressed(b) { b.setAttribute("aria-pressed", b.classList.contains("on") ? "true" : "false"); }
for (const seg of $$(".seg")) { if (!seg.hasAttribute("role")) seg.setAttribute("role", "group"); $$("button", seg).forEach(segPressed); }
new MutationObserver(list => { for (const m of list) if (m.target.matches && m.target.matches(".seg button")) segPressed(m.target); })
  .observe(document.body, { subtree: true, attributes: true, attributeFilter: ["class"] });
document.addEventListener("scroll", e => { if (Tip.at && e.target.contains && e.target.contains(Tip.at)) Tip.hide(); }, true);  // not the log's own auto-scroll

const PAPERS = ["plain", "lined", "squared", "dots", "cross", "blueprint", "isometric"];  // core.PAPERS, in order

// The pen's recent path on the preview, kept as long as the tablet keeps its trail. Line width follows
// pressure, ticks show the tilt, and a dotted line the hover path (each one switchable under Ink trail).
const Ink = {
  pts: [],  // [time, p, q, pressure 0..1024 (0 = hovering), tilt x, tilt y]
  add(list) {
    const now = performance.now();
    for (const r of list || []) this.pts.push([now, ...r]);
    const keep = S && S.cfg.trail_ms ? S.cfg.trail_ms : 0;
    const cut = now - (keep || 1e12);
    let i = 0;
    while (i < this.pts.length && (this.pts[i][0] < cut || (this.pts[i][3] === 0 && this.pts[i][0] < now - 1500))) i++;
    if (i) this.pts.splice(0, i);  // hover fades after 1.5 s, ink after the trail time
    if (this.pts.length > 20000) this.pts.splice(0, this.pts.length - 20000);
  },
  clear() { this.pts = []; },
  draw(ctx, f) {
    const P = this.pts, n = P.length;
    if (n < 2) return;
    const cfg = S.cfg, k = f.w / 900;  // widths in tablet-ish units, scaled to the picture
    const pres = cfg.view_pressure !== false, tilt = cfg.view_tilt !== false, hover = cfg.view_hover !== false;
    ctx.save(); ctx.lineCap = "round"; ctx.lineJoin = "round";
    for (let i = 1; i < n; i++) {
      const a = P[i - 1], b = P[i];
      if (Math.abs(a[1] - b[1]) + Math.abs(a[2] - b[2]) > 0.08) continue;  // left and came back: no join
      const x0 = f.x + a[1] * f.w, y0 = f.y + a[2] * f.h, x1 = f.x + b[1] * f.w, y1 = f.y + b[2] * f.h;
      if (a[3] > 0 && b[3] > 0) {
        ctx.setLineDash([]); ctx.strokeStyle = "#16181c";
        ctx.lineWidth = Math.max(0.8, (pres ? 0.6 + 7 * b[3] / 1024 : 2.2) * k);
      } else if (hover) {
        ctx.setLineDash([2, 4]); ctx.strokeStyle = "rgba(60,90,130,0.55)"; ctx.lineWidth = 1;
      } else continue;
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      if (tilt && b[3] > 0 && i % 10 === 0 && (b[4] || b[5])) {
        ctx.setLineDash([]); ctx.strokeStyle = "rgba(40,110,200,0.6)"; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x1 + b[4] * 0.35, y1 + b[5] * 0.35); ctx.stroke();
      }
    }
    ctx.restore();
  },
};

// the name on the panel pictures is drawn in EB Garamond: draw again once the font is in
if (document.fonts) document.fonts.load('600 36px "EB Garamond"').then(() => { if (S) { Scr.draw(); if (view === "panel") Panel.draw(); } }).catch(() => {});

// The button editor card closes with its ×, with Esc (unless a key is being recorded), and with a click
// anywhere that is neither the card nor a button in the picture.
$("#peClose").onclick = () => Panel.closeCard();
document.addEventListener("keydown", e => { if (e.key === "Escape" && Panel.cardOpen && !Panel.recording) Panel.closeCard(); });
document.addEventListener("mousedown", e => {
  if (!Panel.cardOpen || Panel.recording) return;
  if (e.target.closest("#peEditor, .pm-cell, .tip")) return;
  Panel.closeCard();
});
window.addEventListener("resize", () => Panel.placeCard());

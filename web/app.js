"use strict";
// CDCI-ST Simulation Lab dashboard.
let STATE = null, EVT = null;
const $ = (id) => document.getElementById(id);
const KIND = {}; // facility_kinds, filled from state

function toast(m, err) {
  const t = $("toast"); t.textContent = m; t.className = "toast" + (err ? " err" : ""); t.style.display = "block";
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.style.display = "none"), 3200);
}
async function post(u, b) {
  return (await fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: b ? JSON.stringify(b) : undefined })).json();
}
function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onmessage = (m) => render(JSON.parse(m.data));
  ws.onclose = () => setTimeout(connect, 1500);
  ws.onerror = () => ws.close();
}

// ---- sand table ----
let CITY_READY = false;
function renderMap() {
  if (!CITY_READY) { window.City.init($("sandtable")); CITY_READY = true; }
  window.City.render(STATE);
}

// ---- stats ----
function cls(bad, warn) { return bad ? "v bad" : warn ? "v warn" : "v good"; }
function onoff(ok) { return ok ? "good" : "bad"; }
function renderStats() {
  const d = STATE.derived;
  $("clock").textContent = String(STATE.tick).padStart(3, "0");
  const sev = $("sev"); sev.className = "sev " + d.severity; sev.textContent = d.severity;
  const L = $("s-lives"); L.textContent = d.lives_at_risk; L.className = cls(d.lives_at_risk >= 25, d.lives_at_risk > 0);
  const g = $("s-grid"); g.textContent = d.grid_ok ? "UP" : "DOWN"; g.className = "v " + onoff(d.grid_ok);
  const w = $("s-water"); w.textContent = d.water_ok ? "UP" : "LOST"; w.className = "v " + onoff(d.water_ok);
  const f = $("s-fuel"); f.textContent = d.fuel_ok ? "UP" : "DOWN"; f.className = "v " + onoff(d.fuel_ok);
  const h = $("s-hosp"); h.textContent = d.hospital_powered ? (d.hospital_on_backup ? "BACKUP" : "Utility") : "DARK";
  h.className = cls(!d.hospital_powered, d.hospital_on_backup);
  const a = $("s-air"); a.textContent = d.airport_status.toUpperCase();
  a.className = cls(d.airport_status === "closed", d.airport_status === "degraded");
  const p = $("s-pop"); p.textContent = d.pop_no_power_pct + "%"; p.className = cls(d.pop_no_power_pct >= 50, d.pop_no_power_pct > 0);
  const pw = $("s-popw"); pw.textContent = d.pop_no_water_pct + "%"; pw.className = cls(d.pop_no_water_pct >= 50, d.pop_no_water_pct > 0);
}

// ---- live feed ----
function renderFeed() {
  const srcClass = (e) => e.source === "attacker" ? "attack"
    : (e.source === "defense" || e.source === "blue") ? "blue"
      : e.source === "scenario" ? "scn" : "";
  $("log").innerHTML = STATE.events.slice().reverse().map((e) =>
    `<div class="ev ${e.level} ${srcClass(e)}"><span class="t">T+${String(e.tick).padStart(3, "0")}</span>
      <span class="tg">${e.tag}</span><span class="m">${e.message}</span></div>`).join("");
}

// ---- physical attack palette ----
function renderAttackPalette() {
  const seg = $("evt-seg");
  if (!seg.dataset.built) {
    seg.innerHTML = STATE.event_types.map((e, i) =>
      `<button data-evt="${e.id}" class="${i === 0 ? "on" : ""}">${e.icon} ${e.name.split(" ")[0]}</button>`).join("");
    seg.querySelectorAll("[data-evt]").forEach((b) => b.onclick = () => {
      EVT = b.dataset.evt; seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); renderTargets();
    });
    seg.dataset.built = "1"; EVT = STATE.event_types[0].id;
  }
  renderTargets();
}
function curEvt() { return STATE.event_types.find((e) => e.id === EVT); }
function renderTargets() {
  const et = curEvt(); const sel = $("evt-target");
  if (et.scope === "link") {
    $("tgt-label").textContent = "Target line";
    sel.innerHTML = STATE.town.links.map((l) =>
      `<option value="${l.src}>${l.dst}">${STATE.town.facilities[l.src].name} → ${STATE.town.facilities[l.dst].name} (${l.resource})</option>`).join("");
  } else {
    $("tgt-label").textContent = "Target facility";
    const kinds = new Set(et.targets || []);
    sel.innerHTML = Object.values(STATE.town.facilities).filter((f) => kinds.has(f.kind))
      .map((f) => `<option value="${f.id}">${f.name}</option>`).join("");
  }
}
async function launch() {
  const res = await post("/api/event", { event: EVT, target: $("evt-target").value });
  toast(res.ok ? `⚠ ${res.message}` : (res.blocked ? `🛡 Blocked by ${res.by}` : `✗ ${res.error}`), !res.ok && !res.blocked);
}

// ---- safeguards ----
function renderSafeguards() {
  $("safeguards").innerHTML = STATE.safeguards.map((s) =>
    `<div class="sg ${s.deployed ? "on" : ""}" data-sg="${s.id}" title="${(s.desc || "").replace(/"/g, "&quot;")}">
      <span class="sg-ic">${s.icon || "🛡"}</span><span class="sg-nm">${s.name}</span>
      <span class="sg-tog">${s.deployed ? "✓" : "+"}</span></div>`).join("");
  $("safeguards").querySelectorAll("[data-sg]").forEach((el) => el.onclick = () => {
    const s = STATE.safeguards.find((x) => x.id === el.dataset.sg);
    post("/api/safeguard", { id: s.id, deployed: !s.deployed });
  });
}

// ---- cyber (advanced) ----
function renderCyber() {
  const sel = $("cy-tech");
  if (!sel.dataset.built) {
    sel.innerHTML = STATE.cyber.map((t) => `<option value="${t.id}">${t.id} · ${t.name}</option>`).join("");
    sel.onchange = cyDesc; sel.dataset.built = "1";
  }
  const fac = $("cy-fac");
  fac.innerHTML = Object.values(STATE.town.facilities).map((f) => `<option value="${f.id}">${f.name}</option>`).join("");
  cyDesc();
}
function cyDesc() {
  const t = STATE.cyber.find((x) => x.id === $("cy-tech").value);
  $("cy-desc").textContent = t ? t.desc : "";
}
function renderDefenses() {
  $("defenses").innerHTML = STATE.defenses.map((d) =>
    `<div class="sg ${d.deployed ? "on" : ""}" data-def="${d.id}">
      <span class="sg-nm"><b>${d.id}</b> ${d.name} <span class="mode ${d.mode}">${d.mode.toUpperCase()}</span></span>
      <span class="sg-tog">${d.deployed ? "✓" : "+"}</span></div>`).join("");
  $("defenses").querySelectorAll("[data-def]").forEach((el) => el.onclick = () => {
    const d = STATE.defenses.find((x) => x.id === el.dataset.def);
    post("/api/cyber_defense", { id: d.id, deployed: !d.deployed });
  });
}

// ---- scenario console ----
async function loadPresets() {
  try {
    const p = (await (await fetch("/api/scenario/presets")).json()).presets;
    $("scn-presets").innerHTML = p.map((s, i) => `<span class="chip-s" data-i="${i}" title="${s.text.replace(/"/g, "&quot;")}">${s.title}</span>`).join("");
    $("scn-presets").querySelectorAll("[data-i]").forEach((c) => c.onclick = () => { $("scn-text").value = p[c.dataset.i].text; $("scn-text").focus(); });
  } catch { /* offline */ }
}
async function runScenario() {
  const text = $("scn-text").value.trim();
  if (!text) return toast("Describe a scenario first.", true);
  const b = $("scn-run"); b.disabled = true; b.textContent = "… compiling";
  try {
    const r = await post("/api/scenario/nl", { text, use_ai: $("scn-ai").checked });
    toast(r.ok ? `▶ ${r.title} — ${r.steps} steps (${r.source === "ai" ? "AI" : "on-device"})` : `✗ ${r.error}`, !r.ok);
  } finally { b.disabled = false; b.textContent = "▶ Run Scenario"; }
}
function renderScenario() {
  const sc = STATE.scenario, strip = $("scn-strip");
  if (!sc) { strip.style.display = "none"; return; }
  strip.style.display = "block";
  $("scn-title").textContent = sc.title;
  $("scn-src").textContent = sc.source === "ai" ? "AI" : "parser";
  $("scn-count").textContent = sc.done ? `complete · ${sc.total} steps` : `step ${Math.min(sc.cursor, sc.total)}/${sc.total}`;
  $("scn-bar").style.width = (sc.total ? Math.round(100 * sc.cursor / sc.total) : 0) + "%";
  const last = STATE.events.filter((e) => e.source === "scenario" && e.tag === "STEP").slice(-1)[0];
  $("scn-step").textContent = last ? last.message : (sc.narrative || "");
}

// ---- defended vs undefended comparison ----
const CMP_GLYPH = { power_gen: "⚡", substation: "🔌", water_treatment: "💧", water_pumping: "🚰",
  fuel_depot: "⛽", hospital: "🏥", government: "🏛️", airport: "✈️", telecom: "📡" };
const sevPill = (s) => `<span class="sev ${s}">${s}</span>`;
const fmtRestore = (m) => m.restore_capped ? `>${m.restore_cap} min` : `${m.restore_min} min`;
const facHrs = (min) => (min / 60).toFixed(1);

function cmpColumn(side, m) {
  const strip = m.facility_worst.map((f) =>
    `<span class="cmp-fac ${f.status}" title="${f.name}: ${f.status.toUpperCase()}">${CMP_GLYPH[f.kind] || "■"}</span>`).join("");
  const landed = (m.score.hit || 0) + (m.score.mitigated || 0);
  const row = (k, v, cls = "") => `<div class="cmp-row"><span class="ck">${k}</span><span class="cv ${cls}">${v}</span></div>`;
  return `<div class="cmp-col ${side === "undef" ? "cu" : "cd"}">
    <div class="cmp-col-h"><span class="cmp-dot"></span>${side === "undef" ? "UNDEFENDED" : "DEFENDED — recommended posture"}</div>
    <div class="cmp-sev">${sevPill(m.worst_severity)}</div>
    <div class="cmp-fac-strip">${strip}</div>
    ${row("Peak lives at risk", m.peak_lives_at_risk, m.peak_lives_at_risk >= 25 ? "bad" : m.peak_lives_at_risk > 0 ? "warn" : "good")}
    ${row("Town without power (peak)", m.peak_pop_no_power_pct + "%", m.peak_pop_no_power_pct >= 50 ? "bad" : m.peak_pop_no_power_pct > 0 ? "warn" : "good")}
    ${row("Town without water (peak)", m.peak_pop_no_water_pct + "%", m.peak_pop_no_water_pct >= 50 ? "bad" : m.peak_pop_no_water_pct > 0 ? "warn" : "good")}
    ${row("Facility outage", facHrs(m.outage_facility_min) + " facility-hrs", m.outage_facility_min > 0 ? "warn" : "good")}
    ${row("Time to full restoration", fmtRestore(m), m.restore_capped || m.restore_min > 120 ? "warn" : "good")}
    ${row("Attacks landed", `${landed} / ${m.score.attempts || 0}`, landed > 0 ? "bad" : "good")}
  </div>`;
}

function renderCompare(data) {
  const sgs = data.safeguards_modeled.map((s) => s.name).join(" · ") || "resilience baseline";
  $("cmp-sub").innerHTML = `<b>${data.title}</b> <span class="cmp-srcpill">${data.source === "ai" ? "AI" : "parser"}</span>
    <div class="cmp-modeled">Modeled posture: ${sgs}</div>`;
  $("cmp-body").innerHTML = cmpColumn("undef", data.undefended) +
    `<div class="cmp-vs">vs</div>` + cmpColumn("def", data.defended);

  const d = data.deltas;
  const chip = (big, lbl) => `<div class="cmp-chip"><div class="cmp-chip-v">${big}</div><div class="cmp-chip-k">${lbl}</div></div>`;
  const sevArrow = `${sevPill(d.sev_from)} <span class="cmp-arrow">→</span> ${sevPill(d.sev_to)}`;
  $("cmp-foot").innerHTML =
    `<div class="cmp-roi-title">Safeguard return — what the recommended posture prevents</div>
     <div class="cmp-roi-sev">Worst-case severity ${sevArrow}</div>
     <div class="cmp-chips">
       ${chip(d.lives_avoided, "lives taken off risk")}
       ${chip(d.pop_power_pts + " pts", "less of town blacked out")}
       ${chip(d.pop_water_pts + " pts", "less of town without water")}
       ${chip(facHrs(d.outage_min_avoided), "facility-hrs of outage avoided")}
       ${chip(d.restore_faster_min + " min", "faster to full restoration")}
       ${chip(`${d.attacks_stopped}/${d.attacks_total}`, "attacks blocked or blunted")}
     </div>`;
  $("cmp-scrim").classList.add("open");
}

async function runCompare() {
  const text = $("scn-text").value.trim();
  if (!text) return toast("Describe a scenario first.", true);
  const b = $("scn-compare"); b.disabled = true; b.textContent = "… modeling";
  try {
    const r = await post("/api/scenario/compare", { text, use_ai: $("scn-ai").checked });
    if (!r.ok) return toast(`✗ ${r.error}`, true);
    renderCompare(r);
  } catch (e) { toast("✗ comparison failed", true); }
  finally { b.disabled = false; b.textContent = "⚖ Compare"; }
}

// ---- assessment report (engagement details) ----
const RPT_ACCENTS = ["#0f766e", "#2dd4bf", "#2563eb", "#7c3aed", "#b91c1c", "#334155"];
let RPT_ACCENT = RPT_ACCENTS[0];
function paintSwatches() {
  $("rpt-swatches").innerHTML = RPT_ACCENTS.map((c) =>
    `<span class="rpt-sw ${c === RPT_ACCENT ? "on" : ""}" data-c="${c}" style="background:${c}"></span>`).join("");
  $("rpt-swatches").querySelectorAll("[data-c]").forEach((el) => el.onclick = () => {
    RPT_ACCENT = el.dataset.c; paintSwatches();
  });
}
async function openReport() {
  try {
    const m = await (await fetch("/api/report/meta")).json();
    $("rpt-client").value = m.client || ""; $("rpt-site").value = m.site || "";
    $("rpt-engagement").value = m.engagement || ""; $("rpt-prepared").value = m.prepared_by || "";
    $("rpt-firm").value = m.firm || ""; $("rpt-firmfull").value = m.firm_full || "";
    $("rpt-class").value = m.classification || ""; RPT_ACCENT = m.accent || RPT_ACCENTS[0];
  } catch { /* defaults */ }
  paintSwatches();
  $("rpt-scrim").classList.add("open");
}
function rptClose() { $("rpt-scrim").classList.remove("open"); }
async function generateReport() {
  const meta = {
    client: $("rpt-client").value, site: $("rpt-site").value, engagement: $("rpt-engagement").value,
    prepared_by: $("rpt-prepared").value, firm: $("rpt-firm").value || "CDCI-ST",
    firm_full: $("rpt-firmfull").value, classification: $("rpt-class").value, accent: RPT_ACCENT,
  };
  await post("/api/report/meta", meta);
  rptClose();
  window.open("/api/report.html", "_blank");
}

// ---- main ----
function render(snap) {
  const first = STATE === null;
  STATE = snap; Object.assign(KIND, snap.facility_kinds || {});
  renderMap(); renderStats(); renderFeed(); renderSafeguards(); renderDefenses(); renderScenario();
  renderAttackPalette(); renderCyber();
  $("btn-start").disabled = snap.running; $("btn-pause").disabled = !snap.running;
}

$("btn-start").onclick = () => post("/api/sim/start");
$("btn-pause").onclick = () => post("/api/sim/pause");
$("btn-reset").onclick = () => post("/api/sim/reset");
$("btn-restore").onclick = () => post("/api/restore");
$("btn-report").onclick = openReport;
$("rpt-close").onclick = rptClose;
$("rpt-cancel").onclick = rptClose;
$("rpt-generate").onclick = generateReport;
$("rpt-scrim").onclick = (e) => { if (e.target === $("rpt-scrim")) rptClose(); };
$("btn-launch").onclick = launch;
$("btn-cyber").onclick = async () => {
  const r = await post("/api/cyber", { technique: $("cy-tech").value, facility: $("cy-fac").value });
  toast(r.ok ? "✓ cyber technique executed" : (r.blocked ? "🛡 blocked by defense" : `✗ ${r.error}`), !r.ok && !r.blocked);
};
$("scn-run").onclick = runScenario;
$("scn-compare").onclick = runCompare;
function cmpClose() { $("cmp-scrim").classList.remove("open"); }
$("cmp-close").onclick = cmpClose;
$("cmp-print").onclick = () => window.print();
$("cmp-scrim").onclick = (e) => { if (e.target === $("cmp-scrim")) cmpClose(); };
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { cmpClose(); rptClose(); } });
$("scn-text").addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") runScenario(); });
$("zin").onclick = () => window.City.zoomBy(1.25);
$("zout").onclick = () => window.City.zoomBy(0.8);
$("zreset").onclick = () => window.City.reset();
function drawer(on) { $("drawer").classList.toggle("open", on); $("scrim").classList.toggle("open", on); }
$("btn-advanced").onclick = () => drawer(true);
$("drawer-close").onclick = () => drawer(false);
$("scrim").onclick = () => drawer(false);

(async function init() {
  render(await (await fetch("/api/state")).json());
  loadPresets(); connect();
})();

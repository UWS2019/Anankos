"use strict";
// CDCI-ST Simulation Lab dashboard.
let STATE = null, EVT = null;
const $ = (id) => document.getElementById(id);
const KIND = {}; // facility_kinds, filled from state
// Escape untrusted values (facility names, scenario text, event messages, AI
// output) before putting them in innerHTML — prevents DOM-based XSS.
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function toast(m, err) {
  const t = $("toast"); t.textContent = m; t.className = "toast" + (err ? " err" : ""); t.style.display = "block";
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.style.display = "none"), 3200);
}
async function post(u, b) {
  const r = await (await fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: b ? JSON.stringify(b) : undefined })).json();
  refresh(); // reflect any state change immediately after an action
  return r;
}
// Live updates via lightweight polling — no WebSocket dependency, so the
// server runs on the Python standard library with nothing to install.
let _pollTimer = null;
async function refresh() {
  try { const res = await fetch("/api/state"); if (res.ok) render(await res.json()); } catch (e) { /* transient */ }
}
function connect() {
  if (_pollTimer) clearInterval(_pollTimer);
  _pollTimer = setInterval(refresh, 600);
}

// ---- sand table ----
let CITY_READY = false;
function renderMap() {
  if (!CITY_READY) { window.City.init($("sandtable")); window.City.onNode = openInspector; CITY_READY = true; }
  window.City.render(STATE);
}

// ---- facility inspector (click a node on the sand table) ----
const INS_GLYPH = { power_gen: "⚡", substation: "🔌", water_treatment: "💧", water_pumping: "🚰",
  fuel_depot: "⛽", hospital: "🏥", government: "🏛️", airport: "✈️", telecom: "📡" };
function openInspector(fid, cx, cy) {
  if (!STATE) return;
  const f = STATE.town.facilities[fid]; if (!f) return;
  const st = (STATE.derived.facility_status || {})[fid] || { status: "ok", condition: 1, repair_min: 0 };
  const kindLabel = esc((KIND[f.kind] || {}).label || f.kind);
  const nm = (id) => esc(STATE.town.facilities[id] ? STATE.town.facilities[id].name : id);
  const up = STATE.town.links.filter((l) => l.dst === fid);
  const down = STATE.town.links.filter((l) => l.src === fid);
  const linkLi = (l, other) => `<li><span class="ln-res ${esc(l.resource)}">${esc(l.resource)}</span> ${nm(other)}
    ${l.cut ? '<span class="ln-cut">✂ cut</span>' : ''}</li>`;
  const stPct = Math.round((st.condition != null ? st.condition : 1) * 100);
  const effect = st.status === "down"
    ? `Offline — cascades to ${down.length} downstream link${down.length === 1 ? "" : "s"}.`
    : st.status === "degraded" ? "Degraded — running at reduced capacity or on backup."
      : "Operating normally.";
  const html = `
    <div class="fp-head">
      <span class="fp-ic">${INS_GLYPH[f.kind] || "■"}</span>
      <div><div class="fp-nm">${esc(f.name)}</div><div class="fp-kind">${kindLabel}</div></div>
      <button class="fp-x" id="fp-x">✕</button>
    </div>
    <div class="fp-badges">
      <span class="fp-st ${st.status}">${st.status.toUpperCase()}</span>
      <span class="fp-cond">condition ${stPct}%</span>
      ${st.repair_min ? `<span class="fp-rep">~${Math.round(st.repair_min)} min to restore</span>` : ""}
    </div>
    <div class="fp-effect">${effect}</div>
    <div class="fp-links">
      <div class="fp-col"><div class="fp-lh">Depends on</div><ul>${up.map((l) => linkLi(l, l.src)).join("") || '<li class="fp-none">— source facility</li>'}</ul></div>
      <div class="fp-col"><div class="fp-lh">Feeds</div><ul>${down.map((l) => linkLi(l, l.dst)).join("") || '<li class="fp-none">— end consumer</li>'}</ul></div>
    </div>`;
  const pop = $("fac-pop");
  pop.innerHTML = html; pop.style.display = "block";
  // position near the click, clamped to viewport
  const pw = 300, ph = pop.offsetHeight || 220;
  let x = cx + 14, y = cy + 10;
  if (x + pw > window.innerWidth - 12) x = cx - pw - 14;
  if (y + ph > window.innerHeight - 12) y = Math.max(12, window.innerHeight - ph - 12);
  pop.style.left = Math.max(12, x) + "px"; pop.style.top = y + "px";
  $("fp-x").onclick = closeInspector;
}
function closeInspector() { $("fac-pop").style.display = "none"; }
document.addEventListener("pointerdown", (e) => {
  const pop = $("fac-pop");
  if (pop.style.display === "block" && !pop.contains(e.target) && !(e.target.closest && e.target.closest("#sandtable"))) closeInspector();
});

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
      <span class="tg">${esc(e.tag)}</span><span class="m">${esc(e.message)}</span></div>`).join("");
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
// Rebuild a <select> only when its options actually change, and keep the
// user's current choice. The 600ms poll re-renders everything, so without
// this the dropdown would snap back to the first option (and close) mid-pick.
function fillSelect(sel, html) {
  if (sel.dataset.sig === html) return;       // unchanged — leave it alone
  const prev = sel.value;
  sel.innerHTML = html;
  sel.dataset.sig = html;
  if (prev && [...sel.options].some((o) => o.value === prev)) sel.value = prev;
}
function renderTargets() {
  const et = curEvt(); const sel = $("evt-target");
  if (et.scope === "link") {
    $("tgt-label").textContent = "Target line";
    fillSelect(sel, STATE.town.links.map((l) =>
      `<option value="${esc(l.src + ">" + l.dst)}">${esc(STATE.town.facilities[l.src].name)} → ${esc(STATE.town.facilities[l.dst].name)} (${esc(l.resource)})</option>`).join(""));
  } else {
    $("tgt-label").textContent = "Target facility";
    const kinds = new Set(et.targets || []);
    fillSelect(sel, Object.values(STATE.town.facilities).filter((f) => kinds.has(f.kind))
      .map((f) => `<option value="${esc(f.id)}">${esc(f.name)}</option>`).join(""));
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
  fillSelect($("cy-fac"), Object.values(STATE.town.facilities)
    .map((f) => `<option value="${esc(f.id)}">${esc(f.name)}</option>`).join(""));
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
function money(n, cur = "$") {
  const a = Math.abs(n), sign = n < 0 ? "−" : "";
  if (a >= 1e6) return `${sign}${cur}${(a / 1e6).toFixed(2)}M`;
  if (a >= 1e3) return `${sign}${cur}${Math.round(a / 1e3)}k`;
  return `${sign}${cur}${Math.round(a)}`;
}

function cmpColumn(side, m) {
  const strip = m.facility_worst.map((f) =>
    `<span class="cmp-fac ${esc(f.status)}" title="${esc(f.name)}: ${esc(f.status.toUpperCase())}">${CMP_GLYPH[f.kind] || "■"}</span>`).join("");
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
  const sgs = data.safeguards_modeled.map((s) => esc(s.name)).join(" · ") || "resilience baseline";
  $("cmp-sub").innerHTML = `<b>${esc(data.title)}</b> <span class="cmp-srcpill">${data.source === "ai" ? "AI" : "parser"}</span>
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
     </div>
     ${econBlock(data.economics)}`;
  $("cmp-scrim").classList.add("open");
}

function econBlock(ec) {
  if (!ec) return "";
  const cur = ec.currency || "$";
  const ratio = ec.benefit_cost_ratio != null ? `${ec.benefit_cost_ratio}×` : "—";
  const net = ec.net_benefit;
  const big = (v, k, cls = "") => `<div class="econ-big ${cls}"><div class="eb-v">${v}</div><div class="eb-k">${k}</div></div>`;
  return `
    <div class="econ">
      <div class="roi-title" style="margin-top:18px">Consequence economics <span class="econ-note">· modeled for a population of ${ec.population.toLocaleString()}</span></div>
      <div class="econ-row">
        <div class="econ-loss">
          <div class="el"><span>Undefended loss</span><b class="bad">${money(ec.undefended_loss.total, cur)}</b></div>
          <div class="el"><span>Defended loss</span><b class="good">${money(ec.defended_loss.total, cur)}</b></div>
          <div class="el"><span>Safeguard investment</span><b>${money(ec.investment, cur)}</b></div>
        </div>
        <div class="econ-bigs">
          ${big(money(ec.avoided_loss, cur), "avoided loss")}
          ${big(money(net, cur), "net benefit", net >= 0 ? "pos" : "neg")}
          ${big(ratio, "benefit : cost")}
        </div>
      </div>
      <div class="econ-fine">Modeled estimate. Population-hours without power/water and facility-outage-hours are monetized; lives at risk are reported above, never priced.</div>
    </div>`;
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
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { cmpClose(); rptClose(); closeInspector(); } });
$("scn-text").addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") runScenario(); });
$("zin").onclick = () => window.City.zoomBy(1.25);
$("zout").onclick = () => window.City.zoomBy(0.8);
$("zreset").onclick = () => window.City.reset();
// ---- presentation mode ----
function setPresent(on) {
  document.body.classList.toggle("presenting", on);
  $("exit-present").style.display = on ? "inline-flex" : "none";
  try {
    if (on && !document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
    else if (!on && document.fullscreenElement) document.exitFullscreen().catch(() => {});
  } catch { /* fullscreen unavailable */ }
  if (CITY_READY) setTimeout(() => window.City._apply(), 60);
}
$("btn-present").onclick = () => setPresent(true);
$("exit-present").onclick = () => setPresent(false);
document.addEventListener("fullscreenchange", () => {
  if (!document.fullscreenElement && document.body.classList.contains("presenting")) setPresent(false);
});

function drawer(on) { $("drawer").classList.toggle("open", on); $("scrim").classList.toggle("open", on); }
$("btn-advanced").onclick = () => drawer(true);
$("drawer-close").onclick = () => drawer(false);
$("scrim").onclick = () => drawer(false);

(async function init() {
  render(await (await fetch("/api/state")).json());
  loadPresets(); connect();
})();

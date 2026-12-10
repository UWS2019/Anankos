"use strict";
// CDCI-ST topology builder: compose a town from facility kinds; links auto-wire.
const SVGNS = "http://www.w3.org/2000/svg";
const GLYPH = { power_gen: "⚡", substation: "🔌", water_treatment: "💧", water_pumping: "🚰",
  fuel_depot: "⛽", hospital: "🏥", government: "🏛️", airport: "✈️", telecom: "📡" };
const RES_COLOR = { power: "#fbbf24", water: "#38bdf8", fuel: "#f59e0b", comms: "#34d399" };
let KINDS = {}, TOWN = { name: "Marin", facilities: {}, links: [] }, SEL = null;

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const svg = () => $("canvas");
function el(t, a = {}, txt) { const e = document.createElementNS(SVGNS, t); for (const k in a) e.setAttribute(k, a[k]); if (txt != null) e.textContent = txt; return e; }
function toast(m, err) { const t = $("toast"); t.textContent = m; t.className = "toast" + (err ? " err" : ""); t.style.display = "block"; clearTimeout(toast._t); toast._t = setTimeout(() => (t.style.display = "none"), 2800); }
async function jget(u) { return (await fetch(u)).json(); }
async function jpost(u, b) { return (await fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) })).json(); }

function autowire() {
  const byKind = (k) => Object.values(TOWN.facilities).filter((f) => f.kind === k).map((f) => f.id);
  const one = (k) => byKind(k)[0];
  const L = [];
  const gen = one("power_gen"), sub = one("substation");
  const add = (s, d, r) => { if (s && d && TOWN.facilities[s] && TOWN.facilities[d]) L.push({ src: s, dst: d, resource: r }); };
  if (gen && sub) add(gen, sub, "power");
  const powerSrc = sub || gen;
  ["water_treatment", "water_pumping", "fuel_depot", "hospital", "government", "airport", "telecom"].forEach((k) =>
    byKind(k).forEach((id) => add(powerSrc, id, "power")));
  const tx = one("water_treatment"), pump = one("water_pumping");
  add(tx, pump, "water");
  byKind("hospital").forEach((id) => add(pump, id, "water"));
  byKind("government").forEach((id) => add(pump, id, "water"));
  byKind("hospital").forEach((id) => add(one("fuel_depot"), id, "fuel"));
  byKind("airport").forEach((id) => add(one("telecom"), id, "comms"));
  TOWN.links = L;
}

function renderPalette() {
  $("palette").innerHTML = Object.entries(KINDS).map(([k, v]) =>
    `<div class="pal" data-k="${k}"><span class="ico">${GLYPH[k] || "■"}</span>
      <span><div class="nm">${v.label}</div><div class="meta">${v.cat}</div></span></div>`).join("");
  $("palette").querySelectorAll("[data-k]").forEach((p) => p.onclick = () => addFacility(p.dataset.k));
}
function addFacility(kind) {
  const n = Object.keys(TOWN.facilities).filter((id) => TOWN.facilities[id].kind === kind).length;
  const id = n ? `${kind}_${n + 1}` : kind.split("_").map((w) => w[0]).join("") || kind;
  const idx = Object.keys(TOWN.facilities).length;
  TOWN.facilities[id] = { id, kind, name: KINDS[kind].label + (n ? " " + (n + 1) : ""),
    map: { x: 160 + (idx % 5) * 180, y: 150 + Math.floor(idx / 5) * 160 }, params: {}, condition: 1.0, repair_min: 0.0, flags: {} };
  SEL = id; autowire(); renderAll();
}

function renderCanvas() {
  const s = svg(); s.innerHTML = "";
  TOWN.links.forEach((ln) => {
    const a = TOWN.facilities[ln.src], b = TOWN.facilities[ln.dst]; if (!a || !b) return;
    s.appendChild(el("line", { x1: a.map.x, y1: a.map.y, x2: b.map.x, y2: b.map.y,
      stroke: RES_COLOR[ln.resource] || "#64748b", "stroke-width": ln.resource === "power" ? 2.4 : 2, opacity: .8,
      "stroke-dasharray": ln.resource === "comms" ? "2 6" : "0" }));
  });
  for (const id in TOWN.facilities) {
    const f = TOWN.facilities[id]; const g = el("g", { transform: `translate(${f.map.x},${f.map.y})`, "data-fid": id, style: "cursor:grab" });
    g.appendChild(el("rect", { x: -40, y: -26, width: 80, height: 52, rx: 10, fill: "#16202e",
      stroke: SEL === id ? "#2dd4bf" : "#2b3a4a", "stroke-width": SEL === id ? 2.4 : 1.4 }));
    const ic = el("text", { x: 0, y: -2, "text-anchor": "middle", "font-size": 20 }, GLYPH[f.kind] || "■"); g.appendChild(ic);
    g.appendChild(el("text", { x: 0, y: 18, "text-anchor": "middle", "font-size": 9.5, fill: "#aebcd2", "font-weight": "600" },
      f.name.length > 16 ? f.name.slice(0, 15) + "…" : f.name));
    s.appendChild(g);
  }
  wireDrag();
}
function toView(e) { const r = svg().getBoundingClientRect(); return { x: (e.clientX - r.left) * (1040 / r.width), y: (e.clientY - r.top) * (600 / r.height) }; }
function wireDrag() {
  let drag = null;
  svg().querySelectorAll("[data-fid]").forEach((g) => {
    g.addEventListener("pointerdown", (e) => { e.preventDefault(); const f = TOWN.facilities[g.dataset.fid]; const v = toView(e);
      drag = { f, dx: f.map.x - v.x, dy: f.map.y - v.y }; SEL = g.dataset.fid; renderInspector(); });
    g.addEventListener("pointermove", (e) => { if (!drag) return; const v = toView(e);
      drag.f.map.x = Math.max(50, Math.min(990, Math.round(v.x + drag.dx)));
      drag.f.map.y = Math.max(40, Math.min(560, Math.round(v.y + drag.dy))); renderCanvas(); });
    g.addEventListener("pointerup", () => { drag = null; renderCanvas(); });
  });
}
function renderInspector() {
  const f = SEL && TOWN.facilities[SEL];
  if (!f) { $("inspector").innerHTML = `<div class="hint">Select a facility on the canvas.</div>`; return; }
  $("inspector").innerHTML = `
    <div class="field"><label>Name</label><input id="i-name" value="${esc(f.name)}"></div>
    <div class="row"><b>kind</b> ${esc(KINDS[f.kind] ? KINDS[f.kind].label : f.kind)} <span class="mono">${esc(f.kind)}</span></div>
    ${f.kind === "power_gen" ? `<div class="field"><label>Capacity (MW)</label><input id="i-cap" value="${esc(f.params.capacity_mw || 120)}"></div>` : ""}
    <button id="i-remove" class="danger" style="margin-top:10px;width:100%">Remove facility</button>`;
  $("i-name").oninput = (e) => { f.name = e.target.value; renderCanvas(); };
  if ($("i-cap")) $("i-cap").oninput = (e) => { f.params.capacity_mw = parseFloat(e.target.value) || 120; };
  $("i-remove").onclick = () => { delete TOWN.facilities[SEL]; SEL = null; autowire(); renderAll(); };
}
function renderAll() { renderPalette(); renderCanvas(); renderInspector(); }

async function loadCurrent() {
  const t = await jget("/api/site");
  TOWN = { name: t.name || "Marin", facilities: JSON.parse(JSON.stringify(t.facilities)), links: JSON.parse(JSON.stringify(t.links)) };
  $("site-name").value = TOWN.name; SEL = null; renderAll(); toast("Loaded current town.");
}
async function run() {
  TOWN.name = $("site-name").value || "Custom";
  if (!Object.values(TOWN.facilities).some((f) => f.kind === "power_gen" || f.kind === "substation"))
    return toast("Add a power source (generation or substation) first.", true);
  autowire();
  const r = await jpost("/api/build", { name: TOWN.name, facilities: TOWN.facilities, links: TOWN.links });
  toast(r.ok ? `✓ Built & running (${r.facilities.length} facilities)` : `✗ ${r.error}`, !r.ok);
}
function exportTown() { TOWN.name = $("site-name").value || "Town"; const blob = new Blob([JSON.stringify(TOWN, null, 2)], { type: "application/json" });
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `cdci-town-${TOWN.name.replace(/\s+/g, "_")}.json`; a.click(); URL.revokeObjectURL(a.href); }
function importTown(file) { const r = new FileReader(); r.onload = () => { try {
  const t = JSON.parse(r.result); TOWN = { name: t.name || "Town", facilities: t.facilities || {}, links: t.links || [] };
  $("site-name").value = TOWN.name; SEL = null; renderAll(); toast("Town loaded from file."); } catch { toast("Invalid file.", true); } }; r.readAsText(file); }

$("b-load").onclick = loadCurrent;
$("b-run").onclick = run;
$("b-export").onclick = exportTown;
$("b-import").onclick = () => $("import-file").click();
$("import-file").onchange = (e) => { if (e.target.files[0]) importTown(e.target.files[0]); e.target.value = ""; };
$("b-reset").onclick = async () => { await jpost("/api/sim/reset"); await loadCurrent(); toast("Reset to default town."); };

(async function init() { KINDS = (await jget("/api/catalog")).facility_kinds; await loadCurrent(); })();

"use strict";
/* CDCI-ST sand table: facilities (by kind + condition) and the power/water/
 * fuel/comms lines between them, with damage + repair overlays. Persistent
 * viewport for pan/zoom; redraws only when the visual signature changes. */
const SVGNS = "http://www.w3.org/2000/svg";
function E(t, a = {}, kids) {
  const e = document.createElementNS(SVGNS, t);
  for (const k in a) e.setAttribute(k, a[k]);
  if (kids) (Array.isArray(kids) ? kids : [kids]).forEach((c) => c && e.appendChild(c));
  return e;
}
function label(x, y, s, fill = "#9fb0c8", size = 11, w = "600") {
  const t = E("text", { x, y, "font-size": size, fill, "text-anchor": "middle", "font-weight": w });
  t.textContent = s; return t;
}

const GLYPH = { power_gen: "⚡", substation: "🔌", water_treatment: "💧", water_pumping: "🚰",
  fuel_depot: "⛽", hospital: "🏥", government: "🏛️", airport: "✈️", telecom: "📡" };
const RES_COLOR = { power: "#fbbf24", water: "#38bdf8", fuel: "#f59e0b", comms: "#34d399" };
const ST = { ok: { b: "#1f6b61", f: "#0e2320", t: "#9fe8dd" },
  degraded: { b: "#5a4310", f: "#201707", t: "#fcd48a" },
  down: { b: "#7f1d1d", f: "#1c0d0d", t: "#fca5a5" } };

const City = {
  svg: null, vp: null, layers: {}, tf: { x: 0, y: 0, k: 1 }, _sig: null,

  init(svg) {
    this.svg = svg; svg.innerHTML = "";
    this.vp = E("g", { id: "viewport" }); svg.appendChild(this.vp);
    this.layers.ground = E("g"); this.layers.edges = E("g"); this.layers.nodes = E("g");
    [this.layers.ground, this.layers.edges, this.layers.nodes].forEach((l) => this.vp.appendChild(l));
    this._ground(); this._wire(); this._apply();
  },
  _ground() {
    const g = this.layers.ground;
    g.appendChild(E("rect", { x: 0, y: 0, width: 1040, height: 560, fill: "#0a1019" }));
    ["M80,250 H980", "M330,40 V520", "M620,40 V520", "M80,420 H980"].forEach((d) => {
      g.appendChild(E("path", { d, stroke: "#141d29", "stroke-width": 15, fill: "none", "stroke-linecap": "round" }));
    });
    g.appendChild(E("rect", { x: 6, y: 6, width: 1028, height: 548, rx: 10, fill: "none", stroke: "#1a2636", "stroke-width": 2 }));
    g.appendChild(label(60, 28, "N ▲", "#55657c", 11));
  },

  render(state) {
    const sig = JSON.stringify([
      Object.entries(state.town.facilities).map(([id, f]) => [id, state.derived.facility_status?.[id]?.status, Math.round((f.repair_min || 0) / 10)]),
      state.town.links.map((l) => [l.src, l.dst, !!l.cut]),
    ]);
    if (sig === this._sig) return;
    this._sig = sig;
    this._edges(state); this._nodes(state);
  },

  _pt(state, id) { const m = state.town.facilities[id].map; return { x: m.x, y: m.y }; },

  _edges(state) {
    const g = this.layers.edges; g.innerHTML = "";
    state.town.links.forEach((ln) => {
      const a = this._pt(state, ln.src), b = this._pt(state, ln.dst);
      const cut = !!ln.cut;
      const color = cut ? "#ef4444" : RES_COLOR[ln.resource] || "#64748b";
      const line = E("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: color,
        "stroke-width": ln.resource === "power" ? 2.6 : 2, "stroke-linecap": "round",
        opacity: cut ? 0.85 : 0.8, "stroke-dasharray": cut ? "3 7" : (ln.resource === "comms" ? "2 6" : "0") });
      if (!cut) { line.setAttribute("stroke-dasharray", "2 9");
        line.appendChild(E("animate", { attributeName: "stroke-dashoffset", from: "22", to: "0", dur: "1.1s", repeatCount: "indefinite" })); }
      g.appendChild(line);
      if (cut) { const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
        g.appendChild(label(mx, my + 4, "✂", "#ef4444", 14)); }
    });
  },

  _nodes(state) {
    const g = this.layers.nodes; g.innerHTML = "";
    const fs = state.derived.facility_status || {};
    for (const id in state.town.facilities) {
      const f = state.town.facilities[id];
      const p = f.map; const st = (fs[id] && fs[id].status) || "ok";
      const c = ST[st] || ST.ok;
      const node = E("g", { transform: `translate(${p.x},${p.y})` });
      if (st === "down") {
        const ring = E("circle", { r: 34, fill: "none", stroke: "#ef4444", "stroke-width": 2.5 });
        ring.appendChild(E("animate", { attributeName: "opacity", values: "0.9;0.2;0.9", dur: "1.1s", repeatCount: "indefinite" }));
        node.appendChild(ring);
      }
      node.appendChild(E("rect", { x: -26, y: -24, width: 52, height: 48, rx: 11,
        fill: c.f, stroke: c.b, "stroke-width": st === "ok" ? 1.6 : 2.4 }));
      node.appendChild(label(0, 7, GLYPH[f.kind] || "■", "#fff", 22, "400"));
      node.appendChild(label(0, 38, f.name, c.t, 10.5));
      if (st !== "ok") node.appendChild(label(0, -30, st.toUpperCase(), c.t, 8.5));
      const rep = fs[id] && fs[id].repair_min;
      if (rep) node.appendChild(label(0, 50, `~${rep}m to restore`, "#7d8aa0", 8.5));
      g.appendChild(node);
    }
  },

  _apply() { this.vp.setAttribute("transform", `translate(${this.tf.x},${this.tf.y}) scale(${this.tf.k})`); },
  reset() { this.tf = { x: 0, y: 0, k: 1 }; this._apply(); },
  zoomBy(f, cx, cy) {
    const k2 = Math.min(4, Math.max(0.6, this.tf.k * f)); const r = this.svg.getBoundingClientRect();
    const sx = 1040 / r.width, sy = 560 / r.height;
    const px = (cx == null ? r.width / 2 : cx - r.left) * sx, py = (cy == null ? r.height / 2 : cy - r.top) * sy;
    const ux = (px - this.tf.x) / this.tf.k, uy = (py - this.tf.y) / this.tf.k;
    this.tf.k = k2; this.tf.x = px - ux * k2; this.tf.y = py - uy * k2; this._apply();
  },
  _wire() {
    const svg = this.svg; let drag = null, pinch = null;
    svg.addEventListener("wheel", (e) => { e.preventDefault(); this.zoomBy(e.deltaY < 0 ? 1.12 : 0.89, e.clientX, e.clientY); }, { passive: false });
    svg.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, y: e.clientY, tx: this.tf.x, ty: this.tf.y }; });
    svg.addEventListener("pointermove", (e) => { if (!drag) return;
      const r = svg.getBoundingClientRect(), sx = 1040 / r.width, sy = 560 / r.height;
      this.tf.x = drag.tx + (e.clientX - drag.x) * sx; this.tf.y = drag.ty + (e.clientY - drag.y) * sy; this._apply(); });
    svg.addEventListener("pointerup", () => (drag = null));
    svg.addEventListener("touchmove", (e) => { if (e.touches.length !== 2) return; e.preventDefault();
      const [a, b] = e.touches, d = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
      if (pinch) this.zoomBy(d / pinch, (a.clientX + b.clientX) / 2, (a.clientY + b.clientY) / 2); pinch = d; }, { passive: false });
    svg.addEventListener("touchend", () => (pinch = null));
  },
};
window.City = City;

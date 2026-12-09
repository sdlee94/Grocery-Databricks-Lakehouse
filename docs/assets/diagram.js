// Shared diagram engine for docs/architecture.html (viewer) and docs/architecture-editor.html (editor).
// Geometry, connector routing and SVG markup. No DOM access, so it also runs under Node.
//
// Model (see architecture-diagram.js):
//   shapes: zone {x, y, w, h, title} | text {x, y, text, color, align} | node {x, y (centre), s, icon, fill, label[], labelPos}
//   edges:  {id, type, from, to, route, points[], label {text, dx, dy}, match[]}
//   An edge end is {id, side, t} (fixed connection point: side n|s|e|w, t 0..1 along it),
//   {id} (floating: the side facing the other end is picked each time), or {x, y} (unattached).
(function (root) {
  "use strict";

  // Icons on a 24-unit grid, drawn as strokes. class="body" parts take the node's fill colour.
  const ICON = {
    gear: '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="7"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9 7 7M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1"/>',
    save: '<path d="M5 3h11l3 3v15H5z"/><path d="M8 3v5h8V3"/><rect x="8" y="13" width="8" height="8"/>',
    folder: '<path d="M3 6h6l2 2h10v11H3z"/><path d="M3 11h18"/>',
    db: '<path class="body" d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/><ellipse class="body" cx="12" cy="6" rx="7" ry="3"/><path d="M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"/>',
    inbox: '<path d="M3 13l3-8h12l3 8v6H3z"/><path d="M3 13h5l1 2h6l1-2h5"/><path d="M9.5 7.5l5 4M14.5 7.5l-5 4"/>',
    warn: '<path class="body" d="M12 3l10 18H2z"/><path d="M12 10v5M12 18v.4"/>',
    chart: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 16v-4M12 16V8M17 16v-6"/>',
    pulse: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M6 13h3l2-4 3 7 2-3h2"/>',
    chat: '<path d="M4 5h16v11H9l-5 4z"/><path d="M12 7.5l1 2 2 1-2 1-1 2-1-2-2-1 2-1z"/>',
    bell: '<path d="M6 16v-5a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
    layers: '<path d="M12 2l9 5-9 5-9-5z"/><path d="M3 12l9 5 9-5"/><path d="M3 16.5l9 5 9-5"/>',
    people: '<circle cx="9" cy="8" r="3"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><circle cx="17" cy="9" r="2.5"/><path d="M15.5 14.2c3 .2 5.5 2.6 5.5 5.8"/>',
    funnel: '<path d="M3 4h18l-7 8v7l-4 2v-9z"/>',
    eyeoff: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/><path d="M4 4l16 16"/>',
    tag: '<path d="M3 3h9l9 9-9 9-9-9z"/><circle cx="8" cy="8" r="1.5"/>',
    lineage: '<circle cx="5" cy="6" r="2"/><circle cx="5" cy="18" r="2"/><circle cx="19" cy="12" r="2"/><path d="M7 6h4l6 6M7 18h4l6-6"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    box: '<path d="M12 2l9 5v10l-9 5-9-5V7z"/><path d="M3 7l9 5 9-5M12 12v10"/>',
    branch: '<circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="7" r="2"/><path d="M6 7v10M18 9c0 4-4 5-10.5 8.5"/>',
    bolt: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
    log: '<path d="M6 2h9l4 4v16H6z"/><path d="M9 10h7M9 14h7M9 18h4"/>',
    receipt: '<path d="M5 2h14v20l-3-2-2 2-2-2-2 2-2-2-3 2z"/><path d="M9 8h6M9 12h6M9 16h3"/>',
    cloud: '<path d="M7 18h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.5 1.5A3.3 3.3 0 0 0 7 18z"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3M14 9l2 2"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/>',
    table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M3 15h18M9 10v10"/>',
    code: '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16"/>',
    mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>',
  };

  const EDGE_TYPES = ["data", "reject", "policy", "orch"];
  const EDGE_TYPE_NAMES = { data: "Data flow", reject: "Quarantine", policy: "Access policy", orch: "Orchestration and deploy" };
  const EDGE_COLOUR = { data: "--e-data", reject: "--e-reject", policy: "--e-policy", orch: "--e-orch" };
  // Marker id for an edge type; lit = outlined in the highlight colour.
  const markerId = (type, lit) => `ah-${EDGE_COLOUR[type] ? type : "data"}${lit ? "-lit" : ""}`;
  const ROUTES = ["curved", "orthogonal", "straight"];
  const FILLS = ["", "--bronze", "--silver", "--gold"];
  const END_GAP = 4;      // space left before the target so the arrowhead tip meets the shape
  const LABEL_LINE = 18;  // line height of node labels
  const DIR = { n: [0, -1], s: [0, 1], e: [1, 0], w: [-1, 0] };

  const esc = s => String(s).replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
  const r1 = v => Math.round(v * 10) / 10;
  const shapeMap = model => Object.fromEntries(model.shapes.map(s => [s.id, s]));

  // Bounding box used for selection, snapping and connection. Nodes: the tile only.
  function bounds(s) {
    if (s.type === "node") { const h = s.s / 2; return { x: s.x - h, y: s.y - h, w: s.s, h: s.s }; }
    if (s.type === "text") {
      const w = Math.max(16, String(s.text).length * 8.4), h = 18;
      const x = s.align === "middle" ? s.x - w / 2 : s.align === "end" ? s.x - w : s.x;
      return { x, y: s.y - 14, w, h };
    }
    return { x: s.x, y: s.y, w: s.w, h: s.h };
  }
  const centre = s => { const b = bounds(s); return [b.x + b.w / 2, b.y + b.h / 2]; };
  const connectable = s => s && (s.type === "node" || s.type === "zone");

  // A node's label sits below the tile, so its south connection points sit below the label.
  function labelBottom(s) {
    return s.y + s.s / 2 + 20 + (s.label.length - 1) * LABEL_LINE + 9;
  }

  // The four sides of a shape as line segments, in the direction t runs.
  function sides(s) {
    const b = bounds(s);
    const bottom = s.type === "node" && s.labelPos !== "right" ? labelBottom(s) : b.y + b.h;
    return {
      n: [[b.x, b.y], [b.x + b.w, b.y]],
      s: [[b.x, bottom], [b.x + b.w, bottom]],
      w: [[b.x, b.y], [b.x, b.y + b.h]],
      e: [[b.x + b.w, b.y], [b.x + b.w, b.y + b.h]],
    };
  }

  function anchorPoint(s, side, t) {
    const [[x0, y0], [x1, y1]] = sides(s)[side];
    return [x0 + (x1 - x0) * t, y0 + (y1 - y0) * t];
  }

  // Fixed connection points offered when hovering a shape: side midpoints for nodes,
  // quarter points for zones (zones also accept any point along a side).
  function connectionPoints(s) {
    const ts = s.type === "node" ? [0.5] : [0.25, 0.5, 0.75];
    return Object.keys(DIR).flatMap(side => ts.map(t => ({ side, t, p: anchorPoint(s, side, t) })));
  }

  // Nearest point on the shape's outline to p: {side, t, p, dist}.
  function nearestOnOutline(s, p) {
    let best = null;
    for (const [side, [[x0, y0], [x1, y1]]] of Object.entries(sides(s))) {
      const dx = x1 - x0, dy = y1 - y0, len2 = dx * dx + dy * dy || 1;
      const t = Math.max(0, Math.min(1, ((p[0] - x0) * dx + (p[1] - y0) * dy) / len2));
      const q = [x0 + dx * t, y0 + dy * t], dist = Math.hypot(p[0] - q[0], p[1] - q[1]);
      if (!best || dist < best.dist) best = { side, t, p: q, dist };
    }
    return best;
  }

  // Resolve one end of an edge to a point and an outward direction. ref: a point the edge heads towards.
  function resolveEnd(map, end, ref) {
    const s = end && end.id ? map[end.id] : null;
    if (!connectable(s)) {
      const p = end && end.x != null ? [end.x, end.y] : [0, 0];
      return { p, d: axisToward(p, ref), side: null };
    }
    if (end.side) return { p: anchorPoint(s, end.side, end.t ?? 0.5), d: DIR[end.side], side: end.side };
    // Floating: use the side facing ref.
    const b = bounds(s), c = centre(s);
    const dx = ref[0] - c[0], dy = ref[1] - c[1];
    const side = Math.abs(dx) / b.w > Math.abs(dy) / b.h ? (dx > 0 ? "e" : "w") : (dy > 0 ? "s" : "n");
    let t = 0.5;
    if (s.type === "zone") {
      const [[x0, y0], [x1, y1]] = sides(s)[side];
      t = side === "n" || side === "s" ? (ref[0] - x0) / ((x1 - x0) || 1) : (ref[1] - y0) / ((y1 - y0) || 1);
      t = Math.max(0.05, Math.min(0.95, t));
    }
    return { p: anchorPoint(s, side, t), d: DIR[side], side };
  }
  function axisToward(p, ref) {
    const dx = ref[0] - p[0], dy = ref[1] - p[1];
    return Math.abs(dx) >= Math.abs(dy) ? [Math.sign(dx) || 1, 0] : [0, Math.sign(dy) || 1];
  }
  // A rough point to aim floating ends at: the other end's fixed point, else the other shape's centre.
  function roughPoint(map, end) {
    const s = end && end.id ? map[end.id] : null;
    if (!connectable(s)) return end && end.x != null ? [end.x, end.y] : [0, 0];
    return end.side ? anchorPoint(s, end.side, end.t ?? 0.5) : centre(s);
  }

  // ---------- routing ----------
  const horiz = d => d[0] !== 0;
  const add = (p, d, k) => [p[0] + d[0] * k, p[1] + d[1] * k];

  function orthogonal(p0, d0, p1, d1, pts) {
    const out = [p0];
    if (!pts.length) {
      const G = 18, a = add(p0, d0, G), b = add(p1, d1, G);
      out.push(a);
      if (horiz(d0) && horiz(d1)) {
        const facing = d0[0] > 0 ? b[0] >= a[0] && d1[0] < 0 : b[0] <= a[0] && d1[0] > 0;
        if (facing || d0[0] === d1[0]) {
          const mx = facing ? (p0[0] + p1[0]) / 2 : d0[0] > 0 ? Math.max(a[0], b[0]) : Math.min(a[0], b[0]);
          out.push([mx, a[1]], [mx, b[1]]);
        } else { const my = (a[1] + b[1]) / 2; out.push([a[0], my], [b[0], my]); }
      } else if (!horiz(d0) && !horiz(d1)) {
        const facing = d0[1] > 0 ? b[1] >= a[1] && d1[1] < 0 : b[1] <= a[1] && d1[1] > 0;
        if (facing || d0[1] === d1[1]) {
          const my = facing ? (p0[1] + p1[1]) / 2 : d0[1] > 0 ? Math.max(a[1], b[1]) : Math.min(a[1], b[1]);
          out.push([a[0], my], [b[0], my]);
        } else { const mx = (a[0] + b[0]) / 2; out.push([mx, a[1]], [mx, b[1]]); }
      } else if (horiz(d0)) {
        out.push((b[0] - a[0]) * d0[0] >= 0 ? [b[0], a[1]] : [a[0], b[1]]);
      } else {
        out.push((b[1] - a[1]) * d0[1] >= 0 ? [a[0], b[1]] : [b[0], a[1]]);
      }
      out.push(b, p1);
      return simplify(out);
    }
    // Through waypoints: leave along d0, arrive along d1, elbows in between.
    let prevHoriz = horiz(d0);
    const all = [...pts, p1];
    let cur = p0;
    all.forEach((q, i) => {
      if (cur[0] !== q[0] && cur[1] !== q[1]) {
        const last = i === all.length - 1;
        const firstHoriz = last ? !horiz(d1) : i === 0 ? horiz(d0) : !prevHoriz;
        out.push(firstHoriz ? [q[0], cur[1]] : [cur[0], q[1]]);
        prevHoriz = !firstHoriz;
      } else prevHoriz = cur[1] === q[1];
      out.push(q);
      cur = q;
    });
    return simplify(out);
  }
  function simplify(pts) {
    const out = [];
    for (const p of pts) {
      const a = out[out.length - 2], b = out[out.length - 1];
      if (b && Math.abs(b[0] - p[0]) < 0.01 && Math.abs(b[1] - p[1]) < 0.01) continue;
      if (a && b && ((Math.abs(a[0] - b[0]) < 0.01 && Math.abs(b[0] - p[0]) < 0.01) || (Math.abs(a[1] - b[1]) < 0.01 && Math.abs(b[1] - p[1]) < 0.01))) out[out.length - 1] = p;
      else out.push(p);
    }
    return out;
  }
  const lines = pts => pts.slice(1).map((p, i) => ({ type: "L", p0: pts[i], p1: p }));

  function curved(p0, d0, p1, d1, pts) {
    if (!pts.length) {
      const k0 = Math.max(24, Math.abs(horiz(d0) ? p1[0] - p0[0] : p1[1] - p0[1]) / 2);
      const k1 = Math.max(24, Math.abs(horiz(d1) ? p1[0] - p0[0] : p1[1] - p0[1]) / 2);
      return [{ type: "C", p0, c1: add(p0, d0, k0), c2: add(p1, d1, k1), p1 }];
    }
    // Catmull-Rom through the waypoints, leaving along d0 and arriving along d1.
    const P = [p0, ...pts, p1], n = P.length - 1;
    const dist = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);
    const m = P.map((p, i) => i === 0 ? add([0, 0], d0, dist(P[0], P[1]) * 1.5)
      : i === n ? add([0, 0], d1, -dist(P[n - 1], P[n]) * 1.5)
      : [(P[i + 1][0] - P[i - 1][0]) / 2, (P[i + 1][1] - P[i - 1][1]) / 2]);
    return P.slice(0, -1).map((p, i) => ({ type: "C", p0: p, c1: add(p, m[i], 1 / 3), c2: add(P[i + 1], m[i + 1], -1 / 3), p1: P[i + 1] }));
  }

  function cubicAt(s, t) {
    const u = 1 - t;
    return [0, 1].map(k => u * u * u * s.p0[k] + 3 * u * u * t * s.c1[k] + 3 * u * t * t * s.c2[k] + t * t * t * s.p1[k]);
  }
  // Polyline approximation of segments, for length, midpoint and hit-testing.
  function flatten(segs) {
    const out = [segs[0].p0];
    for (const s of segs) {
      if (s.type === "L") out.push(s.p1);
      else for (let i = 1; i <= 16; i++) out.push(cubicAt(s, i / 16));
    }
    return out;
  }
  function pointAlong(poly, frac) {
    const lens = poly.slice(1).map((p, i) => Math.hypot(p[0] - poly[i][0], p[1] - poly[i][1]));
    let target = lens.reduce((a, b) => a + b, 0) * frac;
    for (let i = 0; i < lens.length; i++) {
      if (target <= lens[i] || i === lens.length - 1) {
        const f = lens[i] ? Math.min(1, target / lens[i]) : 0;
        return [poly[i][0] + (poly[i + 1][0] - poly[i][0]) * f, poly[i][1] + (poly[i + 1][1] - poly[i][1]) * f];
      }
      target -= lens[i];
    }
    return poly[0];
  }
  function pathD(segs) {
    let d = `M${r1(segs[0].p0[0])},${r1(segs[0].p0[1])}`;
    for (const s of segs) d += s.type === "L" ? ` L${r1(s.p1[0])},${r1(s.p1[1])}`
      : ` C${r1(s.c1[0])},${r1(s.c1[1])} ${r1(s.c2[0])},${r1(s.c2[1])} ${r1(s.p1[0])},${r1(s.p1[1])}`;
    return d;
  }

  // Full geometry of an edge: path, segments, start/end points and label anchor.
  function edgeGeometry(model, e, map = shapeMap(model)) {
    const pts = (e.points || []).map(p => [p[0], p[1]]);
    const toRef = pts[0] || roughPoint(map, e.to);
    const a = resolveEnd(map, e.from, toRef);
    const b = resolveEnd(map, e.to, pts[pts.length - 1] || a.p);
    const p1 = add(b.p, b.d, END_GAP);
    const route = e.route || "curved";
    const segs = route === "orthogonal" ? lines(orthogonal(a.p, a.d, p1, b.d, pts))
      : route === "straight" ? lines([a.p, ...pts, p1])
      : curved(a.p, a.d, p1, b.d, pts);
    const poly = flatten(segs);
    return { segs, d: pathD(segs), poly, start: a.p, end: b.p, tip: p1, startSide: a.side, endSide: b.side, mid: pointAlong(poly, 0.5) };
  }

  // Components an edge needs lit to light up itself. Default: its node ends.
  function edgeMatch(model, e, map = shapeMap(model)) {
    if (e.match && e.match.length) return e.match;
    return [e.from, e.to].filter(end => end && map[end.id] && map[end.id].type === "node").map(end => end.id);
  }

  // ---------- markup ----------
  function nodeMarkup(s, idAttr) {
    const h = s.s / 2, k = (s.s - 16) / 24;
    const labels = s.label || [];
    const label = s.labelPos === "right"
      ? `<text class="lbl" x="${s.x + h + 10}" y="${s.y + 6}">${esc(labels[0] || "")}</text>`
      : `<text class="lbl" text-anchor="middle" x="${s.x}" y="${s.y + h + 20}">${labels.map((l, i) => `<tspan x="${s.x}" dy="${i ? LABEL_LINE : 0}">${esc(l)}</tspan>`).join("")}</text>`;
    const fill = s.fill ? ` style="--fill:var(${s.fill})"` : "";
    const icon = (ICON[s.icon] || ICON.box).replaceAll('class="body"', s.fill ? 'style="fill:var(--fill)"' : "");
    return `<g class="node" ${idAttr}${fill}>
      <title>${esc(s.name || labels.join(" "))}${s.kind ? `: ${esc(s.kind)}` : ""}</title>
      <rect class="tile" x="${s.x - h}" y="${s.y - h}" width="${s.s}" height="${s.s}" rx="${s.s > 50 ? 12 : 10}"/>
      <g class="ic" transform="translate(${r1(s.x - 12 * k)} ${r1(s.y - 12 * k)}) scale(${r1(k * 1000) / 1000})">${icon}</g>
      ${label}</g>`;
  }

  // opts.prefix: marker id prefix; opts.nodeAttrs(s): extra attributes for nodes; opts.hit: wide invisible edge strokes for picking.
  function render(model, opts = {}) {
    const map = shapeMap(model), pre = opts.prefix || "d";
    // Lit markers get a highlight-coloured outline to match the edge's halo; the padded viewBox keeps it unclipped.
    const marker = (id, colour, outline) => `<marker id="${pre}-${id}" viewBox="-2 -2 14 14" refX="8" refY="5" markerWidth="9.8" markerHeight="9.8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="var(${colour})"${outline ? ' stroke="var(--hot)" stroke-width="1.6" stroke-linejoin="round"' : ""}/></marker>`;
    let out = `<defs>${EDGE_TYPES.map(t => marker(markerId(t), EDGE_COLOUR[t]) + marker(markerId(t, true), EDGE_COLOUR[t], true)).join("")}</defs>`;
    const of = type => model.shapes.filter(s => s.type === type);
    out += of("zone").map(z => `<g class="zone-g" data-s="${esc(z.id)}"><rect class="zone" x="${z.x}" y="${z.y}" width="${z.w}" height="${z.h}" rx="12"/><text class="ztitle" x="${z.x + 16}" y="${z.y + 24}">${esc(z.title)}</text></g>`).join("");
    out += of("text").map(t => `<text class="dtext ${t.style || ""}" data-s="${esc(t.id)}" x="${t.x}" y="${t.y}" text-anchor="${t.align || "start"}"${t.color ? ` fill="var(${t.color})"` : ""}>${esc(t.text)}</text>`).join("");
    const geo = {};
    for (const e of model.edges) geo[e.id] = edgeGeometry(model, e, map);
    out += model.edges.map(e => `<path class="edge-halo" data-eh="${esc(e.id)}" d="${geo[e.id].d}"/>`).join("");
    out += model.edges.map(e => `<path class="edge ${e.type}" data-e="${esc(e.id)}" d="${geo[e.id].d}" marker-end="url(#${pre}-${markerId(e.type)})"/>`).join("");
    if (opts.hit) out += model.edges.map(e => `<path class="edge-hit" data-e="${esc(e.id)}" d="${geo[e.id].d}"/>`).join("");
    out += model.edges.filter(e => e.label && e.label.text).map(e => {
      const x = r1(geo[e.id].mid[0] + (e.label.dx || 0)), y = r1(geo[e.id].mid[1] + (e.label.dy || 0));
      return `<text class="elbl" data-el="${esc(e.id)}" x="${x}" y="${y}">${e.label.text.split("\n").map((l, i) => `<tspan x="${x}" dy="${i ? 15 : 0}">${esc(l)}</tspan>`).join("")}</text>`;
    }).join("");
    out += of("node").map(s => nodeMarkup(s, `data-c="${esc(s.id)}" data-s="${esc(s.id)}" ${opts.nodeAttrs ? opts.nodeAttrs(s) : ""}`)).join("");
    return { markup: out, geometry: geo };
  }

  const api = { ICON, EDGE_TYPES, EDGE_TYPE_NAMES, EDGE_COLOUR, markerId, ROUTES, FILLS, DIR, END_GAP, esc, shapeMap, bounds, centre, connectable, sides,
    anchorPoint, connectionPoints, nearestOnOutline, edgeGeometry, edgeMatch, flatten, pointAlong, render };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.Diagram = api;
})(typeof globalThis !== "undefined" ? globalThis : this);

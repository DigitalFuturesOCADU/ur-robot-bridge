// 3D view of the arm and gripper on their work surface, with the latest target
// and the workspace box, and the coordinates of both in centimetres.
// With /look, the look point, the look axis and any held object too.
// Plain canvas, no library. World units are metres in the robot base frame,
// z up, as the bridge reports them.

const View3D = (() => {
  const canvas = document.getElementById("view3d");
  const ctx = canvas.getContext("2d");
  const FOV = (32 * Math.PI) / 180;
  const MARGIN_PX = 26; // room around the table for its numbers
  const TRAIL_S = 4;
  const TARGET_FADE_S = 3;
  const TABLE_THICK = 0.019;
  const VIEWS = {
    "3d": { ortho: false, yaw: -1.05, pitch: 0.42 },
    top: { ortho: true, top: true },
    front: { ortho: true, yaw: -Math.PI / 2, pitch: 0 },
    side: { ortho: true, yaw: 0, pitch: 0 },
  };

  let cam = { ...VIEWS["3d"], zoom: 1 };
  let view = "3d";
  let colors = {};
  let data = null; // latest snapshot parts
  let arm = null; // smoothed arm points
  let tool = null; // smoothed TCP
  let grip = null; // smoothed gripper amount, 0 open to 1 closed
  let trail = []; // [{p, t}]
  let ghost = null; // a preview: { plan, t, playing, onTime }
  let fade = 1; // multiplies every alpha while the see-through arm is drawn
  let lastFrame = performance.now();
  let dirty = true;
  let size = { w: 0, h: 0, dpr: 1 };

  // Vector helpers
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const subv = sub;
  const addv = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
  const mulv = (a, k) => [a[0] * k, a[1] * k, a[2] * k];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const len = (a) => Math.hypot(a[0], a[1], a[2]);
  const unit = (a) => { const l = len(a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
  const lerp = (a, b, k) => a.map((v, i) => v + (b[i] - v) * k);

  function readColors() {
    const css = getComputedStyle(document.documentElement);
    const v = (n) => css.getPropertyValue(n).trim();
    colors = {
      ink: v("--ink"), muted: v("--muted"), line: v("--line"), card: v("--card"), bg: v("--bg"),
      tool: v("--accent"), target: v("--ok"), clamped: v("--busy"), path: v("--busy"), stop: v("--stop"),
      // The gripper's own greys, shaded by the light in gripperMark.
      body: [168, 173, 180], arm: [128, 133, 141], dark: [92, 97, 104], pad: [58, 61, 66],
      x: "#d0453a", y: "#2f9e5a", z: "#3a6fd0", look: "#b04ac0",
    };
    dirty = true;
  }

  // What the camera must show: the whole work surface, the full box and the arm.
  function scenePoints() {
    const { min: a, max: b } = data.table;
    // The full box, so a smaller working area does not move the camera.
    const { min: c, max: d } = data.workspace.full || data.workspace;
    const pts = [[0, 0, Math.max(d[2], 0.9)]];
    for (const x of [a[0], b[0]]) for (const y of [a[1], b[1]]) pts.push([x, y, a[2]]);
    for (const x of [c[0], d[0]]) for (const y of [c[1], d[1]]) for (const z of [c[2], d[2]]) pts.push([x, y, z]);
    return pts;
  }

  function directions(c) {
    if (c.top) return { r: [1, 0, 0], u: [0, 1, 0], f: [0, 0, -1] };
    const off = [Math.cos(c.pitch) * Math.cos(c.yaw), Math.cos(c.pitch) * Math.sin(c.yaw), Math.sin(c.pitch)];
    const f = unit(mulv(off, -1));
    const r = unit(cross(f, [0, 0, 1]));
    return { r, u: cross(r, f), f };
  }

  // Camera: returns a function from a world point to [screen x, screen y, depth, pixels per metre].
  // It also has `towards`, the direction from a point to the viewer.
  function camera() {
    const { w, h } = size;
    const pts = scenePoints();
    const full = data.workspace.full || data.workspace;
    const boxMid = lerp(full.min, full.max, 0.5);
    const { r, u, f } = directions(cam);
    const room = [w - 2 * MARGIN_PX, h - 2 * MARGIN_PX];
    // Zooming in moves the middle of the view from the base to the box.
    const near = Math.min(1, Math.max(0, cam.zoom - 1));
    const extent = (list) => {
      const xs = list.map((p) => p[0]), ys = list.map((p) => p[1]);
      return [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    };
    if (cam.ortho) {
      const [x0, x1, y0, y1] = extent(pts.map((p) => [dot(p, r), dot(p, u)]));
      const scale = Math.min(room[0] / (x1 - x0), room[1] / (y1 - y0)) * cam.zoom;
      const mid = lerp([(x0 + x1) / 2, (y0 + y1) / 2], [dot(boxMid, r), dot(boxMid, u)], near);
      const P = (p) => [w / 2 + scale * (dot(p, r) - mid[0]), h / 2 - scale * (dot(p, u) - mid[1]), dot(p, f), scale];
      P.towards = () => mulv(f, -1);
      return P;
    }
    // Fit the view as it opens, and keep that distance while it is turned.
    const start = directions(VIEWS["3d"]);
    const focal = h / 2 / Math.tan(FOV / 2);
    const base = [0, 0, data.table.min[2] + 0.2];
    const project = (p, d, dist) => {
      const v = sub(p, base);
      const z = Math.max(dot(v, d.f) + dist, 0.05);
      return [(focal * dot(v, d.r)) / z, (-focal * dot(v, d.u)) / z];
    };
    let dist = 1.5, shift = 0;
    for (; dist < 40; dist *= 1.03) {
      const [x0, x1, y0, y1] = extent(pts.map((p) => project(p, start, dist)));
      shift = -(y0 + y1) / 2;
      if (2 * Math.max(-x0, x1) <= room[0] && y1 - y0 <= room[1]) break;
    }
    const centre = lerp(base, boxMid, near);
    const eye = subv(centre, mulv(f, dist / cam.zoom));
    const cy = h / 2 + shift * (1 - near);
    const P = (p) => {
      const v = sub(p, eye);
      const z = Math.max(dot(v, f), 0.05);
      return [w / 2 + (focal * dot(v, r)) / z, cy - (focal * dot(v, u)) / z, z, focal / z];
    };
    P.towards = (p) => unit(sub(eye, p));
    return P;
  }

  // Drawing helpers

  function line(P, a, b, color, width = 1, dash = null, alpha = 1) {
    const pa = P(a), pb = P(b);
    ctx.save();
    ctx.globalAlpha = alpha * fade;
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    if (dash) ctx.setLineDash(dash);
    ctx.beginPath();
    ctx.moveTo(pa[0], pa[1]);
    ctx.lineTo(pb[0], pb[1]);
    ctx.stroke();
    ctx.restore();
  }

  function poly(P, points, { stroke, fill, width = 1, alpha = 1, close = false, dash = null }) {
    if (points.length < 2) return;
    ctx.save();
    ctx.globalAlpha = alpha * fade;
    ctx.beginPath();
    points.forEach((p, i) => { const s = P(p); i ? ctx.lineTo(s[0], s[1]) : ctx.moveTo(s[0], s[1]); });
    if (close) ctx.closePath();
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    if (stroke) {
      ctx.strokeStyle = stroke; ctx.lineWidth = width; ctx.lineJoin = "round"; ctx.lineCap = "round";
      if (dash) ctx.setLineDash(dash);
      ctx.stroke();
    }
    ctx.restore();
  }

  // A circle lying flat at height z, as seen by the camera.
  function flatCircle(P, c, radius, z, style) {
    const pts = [];
    for (let i = 0; i < 28; i++) {
      const a = (i / 28) * 2 * Math.PI;
      pts.push([c[0] + radius * Math.cos(a), c[1] + radius * Math.sin(a), z]);
    }
    poly(P, pts, { ...style, close: true });
  }

  function dotAt(P, p, radiusM, color, { ring = false, alpha = 1, minPx = 3, maxPx = Infinity } = {}) {
    const s = P(p);
    const r = Math.min(maxPx, Math.max(minPx, radiusM * s[3]));
    ctx.save();
    ctx.globalAlpha = alpha * fade;
    ctx.beginPath();
    ctx.arc(s[0], s[1], r, 0, 2 * Math.PI);
    if (ring) { ctx.strokeStyle = color; ctx.lineWidth = 2.5; ctx.stroke(); }
    else { ctx.fillStyle = color; ctx.fill(); ctx.strokeStyle = colors.card; ctx.lineWidth = 1.5; ctx.stroke(); }
    ctx.restore();
  }

  function textAt(x, y, text, color, align = "left", weight = "") {
    ctx.save();
    ctx.font = `${weight} 11px system-ui, sans-serif`;
    ctx.textAlign = align;
    ctx.textBaseline = align === "center" ? "middle" : "alphabetic";
    // An edge in the card's colour, so numbers stay readable over lines.
    ctx.strokeStyle = colors.card;
    ctx.lineWidth = 3;
    ctx.lineJoin = "round";
    ctx.strokeText(text, x, y);
    ctx.fillStyle = color;
    ctx.fillText(text, x, y);
    ctx.restore();
  }

  function label(P, p, text, color, dx = 6, dy = -6) {
    const s = P(p);
    textAt(s[0] + dx, s[1] + dy, text, color);
  }

  const cmText = (m) => String(Math.round(m * 1000) / 10 || 0);

  // The work surface: its whole top with the seam and the hole for the base, a
  // 10 cm grid, and its x and y in centimetres along the two nearest edges.
  function drawTable(P) {
    const { min: [x0, y0, z], max: [x1, y1], hole } = data.table;
    const under = z - TABLE_THICK;
    const corners = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
    const normals = [[0, -1, 0], [1, 0, 0], [0, 1, 0], [-1, 0, 0]];
    corners.forEach((a, i) => {
      const b = corners[(i + 1) % 4];
      if (dot(P.towards([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, z]), normals[i]) <= 0) return;
      poly(P, [[...a, z], [...b, z], [...b, under], [...a, under]], { fill: colors.line, stroke: colors.muted, close: true });
    });
    poly(P, corners.map((c) => [...c, z]), { fill: colors.bg, stroke: colors.muted, width: 1.25, close: true });
    const lines = (lo, hi, step) => {
      const out = [];
      for (let k = Math.ceil(lo / step - 1e-6); k * step <= hi + 1e-6; k++) out.push(k * step);
      return out;
    };
    for (const x of lines(x0, x1, 0.1)) line(P, [x, y0, z], [x, y1, z], colors.line, 1, null, 0.7);
    for (const y of lines(y0, y1, 0.1)) line(P, [x0, y, z], [x1, y, z], colors.line, 1, null, 0.7);
    line(P, [0, y0, z], [0, y1, z], colors.muted, 1, null, 0.6); // where the two sheets meet
    if (hole > 0) flatCircle(P, [0, 0], hole / 2, z, { fill: colors.line, stroke: colors.muted });

    const view = P.towards([0, 0, z]);
    const flat = Math.abs(view[2]) < 0.05; // seen from the side, so numbers go under the edge
    const numbers = (axis, lo, hi, edge, out) => {
      const at = (v, gap) => (axis === "x" ? [v, edge + out * gap, z] : [edge + out * gap, v, z]);
      const a = P(at(lo, 0)), b = P(at(hi, 0));
      const perMetre = Math.hypot(a[0] - b[0], a[1] - b[1]) / (hi - lo);
      const step = [0.2, 0.4, 1].find((s) => s * perMetre >= 30);
      if (!step) return;
      const drop = flat ? 14 : 0;
      const values = lines(lo, hi, step);
      values.forEach((v, i) => {
        const s = P(at(v, flat ? 0 : 0.07));
        const last = i === values.length - 1; // the last one names the axis
        textAt(s[0], s[1] + drop, last ? `${axis} ${cmText(v)}` : cmText(v), last ? colors[axis] : colors.muted, "center", last ? "600" : "");
      });
    };
    if (cam.top) { numbers("x", x0, x1, y0, -1); numbers("y", y0, y1, x0, -1); return; }
    numbers("x", x0, x1, view[1] < 0 ? y0 : y1, view[1] < 0 ? -1 : 1);
    numbers("y", y0, y1, view[0] < 0 ? x0 : x1, view[0] < 0 ? -1 : 1);
  }

  // The box's coordinates: x and y at its floor's corners, z at its floor and top.
  function boxNumbers(P, ws) {
    const [x0, y0, z0] = ws.min, [x1, y1, z1] = ws.max;
    const mid = P([(x0 + x1) / 2, (y0 + y1) / 2, z0]);
    const from = cam.top ? null : directions(cam).f;
    const seesX = cam.top || Math.abs(from[0]) < 0.97 || Math.abs(from[2]) > 0.05;
    const seesY = cam.top || Math.abs(from[1]) < 0.97 || Math.abs(from[2]) > 0.05;
    const seen = new Set();
    for (const [x, y] of [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) {
      const text = seesX && seesY ? `${cmText(x)}, ${cmText(y)}` : seesX ? `x ${cmText(x)}` : `y ${cmText(y)}`;
      if (seen.has(text)) continue; // seen from the side, two corners are one
      seen.add(text);
      const s = P([x, y, z0]);
      const left = s[0] < mid[0];
      const below = cam.top ? s[1] > mid[1] : s[1] >= mid[1] - 2;
      textAt(s[0] + (left ? -5 : 5), s[1] + (below ? 13 : -5), text, colors.ink, left ? "right" : "left", "600");
    }
    if (cam.top) return;
    // z on the upright edge furthest to the right, clear of the arm and the base.
    const edge = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].reduce((a, b) => (P([...b, z0])[0] > P([...a, z0])[0] ? b : a));
    for (const [z, dy] of [[z0, -20], [z1, 4]]) {
      const s = P([...edge, z]);
      textAt(s[0] + 6, s[1] + dy, `z ${cmText(z)}`, colors.ink, "left", "600");
    }
  }

  // A point's drop line and shadow on the table, so its height reads at a glance.
  function grounded(P, p, tableZ, color, alpha = 1) {
    line(P, p, [p[0], p[1], tableZ], color, 1, [3, 3], 0.6 * alpha);
    flatCircle(P, p, 0.018, tableZ, { fill: color, alpha: 0.22 * alpha });
  }

  // The look axis, "+x" to "-z", in the base frame.
  function lookVector(axes, name) {
    const v = axes[name[1]];
    return v ? mulv(v, name[0] === "-" ? -1 : 1) : null;
  }

  // A gripper sketch with its fingertips at p: two fingers along the tool's
  // pointing axis, spread along its x axis, so turn and tilt both show.
  function toolMark(P, p, axes, color, alpha) {
    const palm = addv(p, mulv(axes.z, -0.04));
    const half = mulv(axes.x, 0.03);
    line(P, palm, addv(palm, mulv(axes.z, -0.05)), color, 3, null, alpha);
    line(P, addv(palm, half), subv(palm, half), color, 3, null, alpha);
    line(P, addv(palm, half), addv(p, half), color, 2.5, null, alpha);
    line(P, subv(palm, half), subv(p, half), color, 2.5, null, alpha);
  }

  // The gripper itself, bolted to the flange: solid parts, farthest first.
  function drawGripper(P, flange, axes, model, closed) {
    const turn = (v) => addv(addv(mulv(axes.x, v[0]), mulv(axes.y, v[1])), mulv(axes.z, v[2]));
    const { base, slices } = Gripper3D.parts(model, closed);
    const palm = addv(flange, mulv(axes.z, 0.055)); // where the base ends
    const towards = P.towards(palm);
    const order = dot(towards, axes.y) > 0 ? slices : [...slices].reverse();
    const groups = dot(towards, axes.z) > 0 ? [base, ...order] : [...order, base];
    const faces = groups.flatMap((group) => group
      .map((face) => {
        const pts = face.pts.map((p) => addv(flange, turn(p)));
        const mid = mulv(pts.reduce(addv), 1 / pts.length);
        return { ...face, pts, n: turn(face.n), mid, depth: P(mid)[2] };
      })
      .filter((face) => dot(P.towards(face.mid), face.n) > 0) // the rest face away
      .sort((a, b) => b.depth - a.depth));
    const { r, u, f } = directions(cam);
    const light = unit(addv(addv(mulv(u, 0.7), mulv(r, -0.45)), mulv(f, -0.6)));
    for (const { pts, n, kind, smooth } of faces) {
      const shade = 0.72 + 0.4 * Math.max(0, dot(n, light));
      const rgb = (k) => `rgb(${colors[kind].map((c) => Math.round(Math.min(255, c * k))).join(",")})`;
      // Round sides are outlined in their own colour, so they read as one surface.
      poly(P, pts, { fill: rgb(shade), stroke: rgb(smooth ? shade : shade * 0.6), width: 0.75, close: true });
    }
  }

  // The arm's links and gripper, far parts first.
  function drawArm(P, points, flangeAxes) {
    const flange = points[points.length - 2];
    const model = flangeAxes && data.gripperModel;
    const segs = [];
    for (let i = 1; i < points.length; i++) {
      const isTool = i === points.length - 1;
      const [a, b] = [points[i - 1], points[i]];
      const depth = P(lerp(a, b, 0.5))[2];
      if (isTool && model) {
        segs.push({ depth, draw: () => drawGripper(P, flange, flangeAxes, model, grip || 0) });
        continue;
      }
      segs.push({ depth, draw: () => {
        const width = Math.max(2, (isTool ? 0.03 : 0.07) * P(lerp(a, b, 0.5))[3]);
        line(P, a, b, isTool ? colors.ink : colors.muted, width, null, isTool ? 0.85 : 0.75);
        for (const p of [a, b]) if (p !== points[0] && p !== points[points.length - 1]) dotAt(P, p, 0.035, colors.muted, { alpha: 0.9, minPx: 2 });
      } });
    }
    segs.sort((a, b) => b.depth - a.depth);
    for (const seg of segs) seg.draw();
  }

  // The previewed arm at time t, between the two frames around it.
  function ghostAt(frames, t) {
    let i = frames.findIndex((f) => f.t >= t);
    if (i < 0) i = frames.length - 1;
    const b = frames[i], a = frames[Math.max(0, i - 1)];
    const k = b.t > a.t ? (t - a.t) / (b.t - a.t) : 1;
    const axes = {};
    for (const n of ["x", "y", "z"]) axes[n] = unit(lerp(a.axes[n], b.axes[n], k));
    return { arm: a.arm.map((p, j) => lerp(p, b.arm[j], k)), axes };
  }

  function draw() {
    const now = performance.now();
    const dt = Math.min(0.1, (now - lastFrame) / 1000);
    lastFrame = now;
    const { w, h, dpr } = size;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!data) return false;

    // Ease the drawn arm toward the latest reading, so 10 Hz polling looks smooth.
    let moving = false;
    const k = 1 - Math.exp(-dt / 0.06);
    if (data.arm) {
      if (!arm || arm.length !== data.arm.length) arm = data.arm.map((p) => p.slice());
      arm = arm.map((p, i) => { const q = lerp(p, data.arm[i], k); if (len(sub(q, data.arm[i])) > 1e-4) moving = true; return q; });
    }
    if (data.position) {
      tool = tool ? lerp(tool, data.position, k) : data.position.slice();
      if (len(sub(tool, data.position)) > 1e-4) moving = true;
    }

    if (data.closed !== null) {
      grip = grip === null ? data.closed : grip + (data.closed - grip) * k;
      if (Math.abs(grip - data.closed) > 1e-3) moving = true;
    }

    const P = camera();
    const ws = data.workspace;
    const tz = ws.table_z;
    const [x0, y0, z0] = ws.min;
    const [x1, y1, z1] = ws.max;
    const full = ws.full || ws;

    drawTable(P);

    // Robot base and its axes.
    flatCircle(P, [0, 0], 0.095, tz, { fill: colors.muted, alpha: 0.35, stroke: colors.muted });
    const axis = 0.2;
    line(P, [0, 0, tz], [axis, 0, tz], colors.x, 2);
    line(P, [0, 0, tz], [0, axis, tz], colors.y, 2);
    line(P, [0, 0, tz], [0, 0, tz + axis], colors.z, 2);
    label(P, [axis, 0, tz], "x", colors.x, 4, 4);
    label(P, [0, axis, tz], "y", colors.y, 4, 4);
    label(P, [0, 0, tz + axis], "z", colors.z, 4, 0);

    // Workspace box: floor tinted, edges drawn, and its outline on the table
    // below. When the working area is
    // smaller, the full box is drawn faint and dashed around it.
    const EDGES = [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]];
    if (!ws.is_full && ws.full) {
      const [fx0, fy0, fz0] = full.min, [fx1, fy1, fz1] = full.max;
      const f = (i) => [i & 1 ? fx1 : fx0, i & 2 ? fy1 : fy0, i & 4 ? fz1 : fz0];
      for (const [a, b] of EDGES) line(P, f(a), f(b), colors.muted, 1, [4, 4], 0.6);
    }
    poly(P, [[x0, y0, tz], [x1, y0, tz], [x1, y1, tz], [x0, y1, tz]], { stroke: colors.ink, dash: [2, 4], alpha: 0.45, close: true });
    poly(P, [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0]], { fill: colors.tool, alpha: 0.06, close: true });
    const c = (i) => [i & 1 ? x1 : x0, i & 2 ? y1 : y0, i & 4 ? z1 : z0];
    for (const [a, b] of EDGES) line(P, c(a), c(b), colors.ink, 1.25, null, 0.55);

    const target = data.target;
    const targetAlpha = target ? Math.max(0, 1 - Math.max(0, target.age - 0.5) / TARGET_FADE_S) : 0;
    if (tool) grounded(P, tool, tz, colors.tool);
    if (target && targetAlpha > 0 && target.accepted) grounded(P, target.accepted, tz, colors.target, targetAlpha);

    // The planned tool path of a clip, or the straight line of a /move, start to end.
    const path = data.clipPath || data.movePath || (ghost && ghost.path);
    if (path && path.length > 1) {
      poly(P, path, { stroke: colors.path, width: 2, alpha: 0.8, dash: [6, 4] });
      dotAt(P, path[path.length - 1], 0.01, colors.path, { ring: true });
      const end = path[path.length - 1];
      const apart = !tool || Math.hypot(P(end)[0] - P(tool)[0], P(end)[1] - P(tool)[1]) > 30;
      if (apart) label(P, end, data.clipPath ? "clip end" : data.movePath ? "move end" : "preview end", colors.path);
    }

    // Recent tool path, fading with age.
    const t = now / 1000;
    for (let i = 1; i < trail.length; i++) {
      const age = t - trail[i].t;
      line(P, trail[i - 1].p, trail[i].p, colors.tool, 3, null, Math.max(0, 0.9 * (1 - age / TRAIL_S)));
    }

    if (arm) drawArm(P, arm, data.flangeAxes);

    // A preview: the arm as it would be, see-through, with the tool's height on the table.
    if (ghost) {
      if (ghost.playing) {
        ghost.t = Math.min(ghost.plan.seconds, ghost.t + dt);
        if (ghost.t >= ghost.plan.seconds) ghost.playing = false;
        ghost.onTime(ghost.t);
      }
      const at = ghostAt(ghost.plan.frames, ghost.t);
      const tip = at.arm[at.arm.length - 1];
      grounded(P, tip, tz, colors.path);
      fade = 0.45;
      drawArm(P, at.arm, at.axes);
      fade = 1;
      dotAt(P, tip, 0.016, colors.path, { maxPx: 7 });
    }
    boxNumbers(P, ws);

    // Target: as accepted (inside the box) and as sent, when it was clamped or rejected.
    if (target && targetAlpha > 0) {
      const sent = target.requested;
      const got = target.accepted;
      if (got && len(sub(sent, got)) > 0.001) {
        line(P, sent, got, colors.clamped, 1.5, [4, 3], targetAlpha);
        dotAt(P, sent, 0.018, colors.clamped, { ring: true, alpha: targetAlpha });
        label(P, sent, "sent, clamped", colors.clamped);
      } else if (!got) {
        dotAt(P, sent, 0.018, colors.stop, { ring: true, alpha: targetAlpha });
        label(P, sent, "rejected", colors.stop);
      }
      if (got) {
        dotAt(P, got, 0.022, colors.target, { ring: true, alpha: targetAlpha });
        // Name the target only when it is apart from the tool, so the labels do not overlap.
        const near = tool && Math.hypot(P(got)[0] - P(tool)[0], P(got)[1] - P(tool)[1]) < 30;
        if (!near) label(P, got, "target", colors.target, 8, 14);
      }
      if (target.goal && tool) line(P, tool, target.goal, colors.target, 1, [2, 3], 0.8 * targetAlpha);
      if (got && target.axes) toolMark(P, got, target.axes, colors.target, targetAlpha * 0.9);
    }

    // Looking: the look point, and a ray along the look axis toward it.
    const look = data.look;
    const pointing = look && data.axes ? lookVector(data.axes, look.axis) : null;
    const lookAlpha = look && look.last ? Math.max(0, 1 - Math.max(0, look.last.age - 0.5) / TARGET_FADE_S) : 0;
    if (tool && pointing && lookAlpha > 0) {
      const lp = look.last.point;
      grounded(P, lp, tz, colors.look, lookAlpha);
      dotAt(P, lp, 0.02, colors.look, { ring: true, alpha: lookAlpha });
      label(P, lp, "look", colors.look, 8, 14);
      const reach = len(sub(lp, tool));
      line(P, tool, addv(tool, mulv(pointing, reach)), colors.look, 1.5, [5, 4], 0.9 * lookAlpha);
    }

    // The tool last, on top, with its pointing direction and turn.
    if (tool && data.axes && !data.gripperModel) toolMark(P, tool, data.axes, colors.tool, 1);
    if (tool && data.axes) {
      // The tool's own axes, so the look axis is easy to pick. The chosen one is longer.
      for (const k of ["x", "y", "z"]) {
        const chosen = look && look.axis[1] === k;
        const end = addv(tool, mulv(data.axes[k], chosen ? 0.09 : 0.05));
        line(P, tool, end, colors[k], chosen ? 3 : 1.5, null, 0.95);
        if (chosen) label(P, end, look.axis, colors[k], 4, 4);
      }
    }
    if (tool && pointing && look.length > 0) {
      // The held object, from the gripper tip along the look axis.
      line(P, tool, addv(tool, mulv(pointing, look.length)), colors.ink, 5, null, 0.55);
    }
    if (tool) {
      dotAt(P, tool, 0.016, colors.tool, { maxPx: 7 });
      label(P, tool, "tool", colors.tool);
    }

    return (
      moving || trail.length > 0 || (ghost && ghost.playing) ||
      (target && targetAlpha > 0 && target.age < TARGET_FADE_S + 1) ||
      (lookAlpha > 0 && look.last.age < TARGET_FADE_S + 1)
    );
  }

  function loop() {
    const more = draw();
    dirty = false;
    if (more) requestAnimationFrame(loop);
    else animating = false;
  }
  let animating = false;
  function request() {
    if (animating) return;
    animating = true;
    lastFrame = performance.now();
    requestAnimationFrame(loop);
  }

  function resize() {
    const rect = canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    size = { w: rect.width, h: rect.height, dpr };
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    request();
  }

  function setView(name) {
    view = name;
    cam = { ...VIEWS[name], zoom: 1 };
    document.querySelectorAll("[data-view]").forEach((b) => b.classList.toggle("on", b.dataset.view === name));
    request();
  }

  // Drag to turn (switches to the 3D view), scroll to zoom, double-click to reset.
  let drag = null;
  canvas.addEventListener("pointerdown", (e) => {
    drag = { x: e.clientX, y: e.clientY };
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag) return;
    if (view !== "3d" || cam.ortho) {
      const zoom = cam.zoom;
      setView("3d");
      cam.zoom = zoom;
    }
    cam.yaw -= (e.clientX - drag.x) * 0.008;
    cam.pitch = Math.max(-0.1, Math.min(1.45, cam.pitch + (e.clientY - drag.y) * 0.008));
    drag = { x: e.clientX, y: e.clientY };
    request();
  });
  canvas.addEventListener("pointerup", () => { drag = null; });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    cam.zoom = Math.max(0.5, Math.min(5, cam.zoom * Math.exp(-e.deltaY * 0.0015)));
    request();
  }, { passive: false });
  canvas.addEventListener("dblclick", () => setView(view));
  document.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));

  new ResizeObserver(resize).observe(canvas);
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", readColors);
  readColors();

  return {
    // Show a planned motion with a see-through arm, or end it with null.
    preview(plan, onTime) {
      ghost = plan && { plan, onTime, t: 0, playing: true, path: plan.frames.map((f) => f.arm[f.arm.length - 1]) };
      if (ghost) onTime(0);
      request();
    },
    previewAt(t, playing) {
      if (!ghost) return;
      ghost.t = t;
      ghost.playing = playing;
      ghost.onTime(t);
      request();
    },
    update(s) {
      data = {
        workspace: s.workspace,
        arm: s.arm,
        position: s.position,
        axes: s.axes,
        flangeAxes: s.flange_axes,
        table: s.table,
        gripperModel: s.gripper_model,
        closed: s.gripper && s.gripper.connected ? s.gripper.closed : null,
        target: s.target,
        look: s.look,
        clipPath: s.clips && s.clips.playing ? s.clips.playing.path : null,
        movePath: s.move ? [s.move.from, s.move.to] : null,
      };
      const t = performance.now() / 1000;
      if (s.position) {
        const last = trail[trail.length - 1];
        if (!last || len(sub(last.p, s.position)) > 0.001) trail.push({ p: s.position.slice(), t });
      }
      while (trail.length && t - trail[0].t > TRAIL_S) trail.shift();
      request();
    },
  };
})();

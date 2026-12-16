// 3D view of the arm, the tool, the latest target and the workspace box.
// With /look, the look point, the look axis and any held object too.
// Plain canvas, no library. World units are metres in the robot base frame,
// z up, as the bridge reports them.

const View3D = (() => {
  const canvas = document.getElementById("view3d");
  const ctx = canvas.getContext("2d");
  const FOV = (32 * Math.PI) / 180;
  const TRAIL_S = 4;
  const TARGET_FADE_S = 3;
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
  let trail = []; // [{p, t}]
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
      x: "#d0453a", y: "#2f9e5a", z: "#3a6fd0", look: "#b04ac0",
    };
    dirty = true;
  }

  // The scene's middle and size, from the box and the robot base.
  function sceneFrame() {
    // Frame the full box, so a smaller working area does not move the camera.
    const ws = data.workspace.full || data.workspace;
    const lo = [Math.min(ws.min[0], -0.1), Math.min(ws.min[1], -0.1), data.workspace.table_z];
    const hi = [Math.max(ws.max[0], 0.1), Math.max(ws.max[1], 0.1), Math.max(ws.max[2], 0.8)];
    const center = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + 0.42 * (hi[2] - lo[2])];
    const radius = len(sub(hi, lo)) / 2;
    return { center, radius };
  }

  // Camera: returns a function from a world point to [screen x, screen y, depth].
  function camera() {
    const { center, radius } = sceneFrame();
    const { w, h } = size;
    const cx = w / 2;
    const cy = h / 2;
    let r, u, f;
    if (cam.top) {
      r = [1, 0, 0]; u = [0, 1, 0]; f = [0, 0, -1];
    } else {
      const off = [Math.cos(cam.pitch) * Math.cos(cam.yaw), Math.cos(cam.pitch) * Math.sin(cam.yaw), Math.sin(cam.pitch)];
      f = unit([-off[0], -off[1], -off[2]]);
      r = unit(cross(f, [0, 0, 1]));
      u = cross(r, f);
    }
    if (cam.ortho) {
      const scale = (Math.min(w, h) / (2 * radius)) * 1.05 * cam.zoom;
      return (p) => {
        const v = sub(p, center);
        return [cx + scale * dot(v, r), cy - scale * dot(v, u), dot(v, f), scale];
      };
    }
    const focal = h / 2 / Math.tan(FOV / 2);
    const dist = (radius / Math.sin(FOV / 2)) * 0.72 / cam.zoom;
    const eye = center.map((c, i) => c - f[i] * dist);
    return (p) => {
      const v = sub(p, eye);
      const z = Math.max(dot(v, f), 0.05);
      return [cx + (focal * dot(v, r)) / z, cy - (focal * dot(v, u)) / z, z, focal / z];
    };
  }

  // Drawing helpers

  function line(P, a, b, color, width = 1, dash = null, alpha = 1) {
    const pa = P(a), pb = P(b);
    ctx.save();
    ctx.globalAlpha = alpha;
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
    ctx.globalAlpha = alpha;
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

  function dotAt(P, p, radiusM, color, { ring = false, alpha = 1, minPx = 3 } = {}) {
    const s = P(p);
    const r = Math.max(minPx, radiusM * s[3]);
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.beginPath();
    ctx.arc(s[0], s[1], r, 0, 2 * Math.PI);
    if (ring) { ctx.strokeStyle = color; ctx.lineWidth = 2.5; ctx.stroke(); }
    else { ctx.fillStyle = color; ctx.fill(); ctx.strokeStyle = colors.card; ctx.lineWidth = 1.5; ctx.stroke(); }
    ctx.restore();
  }

  function label(P, p, text, color, dx = 6, dy = -6) {
    const s = P(p);
    ctx.save();
    ctx.fillStyle = color;
    ctx.font = "11px system-ui, sans-serif";
    ctx.fillText(text, s[0] + dx, s[1] + dy);
    ctx.restore();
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

    const P = camera();
    const ws = data.workspace;
    const tz = ws.table_z;
    const [x0, y0, z0] = ws.min;
    const [x1, y1, z1] = ws.max;
    const full = ws.full || ws;

    // Table, with a 10 cm grid.
    const tx0 = Math.min(full.min[0], -0.2) - 0.2, tx1 = Math.max(full.max[0], 0.2) + 0.2;
    const ty0 = Math.min(full.min[1], -0.2) - 0.15, ty1 = Math.max(full.max[1], 0.2) + 0.15;
    poly(P, [[tx0, ty0, tz], [tx1, ty0, tz], [tx1, ty1, tz], [tx0, ty1, tz]], { fill: colors.bg, stroke: colors.line, close: true });
    for (let x = Math.ceil(tx0 * 10) / 10; x <= tx1 + 1e-9; x += 0.1) line(P, [x, ty0, tz], [x, ty1, tz], colors.line, 1, null, 0.7);
    for (let y = Math.ceil(ty0 * 10) / 10; y <= ty1 + 1e-9; y += 0.1) line(P, [tx0, y, tz], [tx1, y, tz], colors.line, 1, null, 0.7);

    // Robot base and its axes.
    flatCircle(P, [0, 0], 0.095, tz, { fill: colors.muted, alpha: 0.35, stroke: colors.muted });
    const axis = 0.2;
    line(P, [0, 0, tz], [axis, 0, tz], colors.x, 2);
    line(P, [0, 0, tz], [0, axis, tz], colors.y, 2);
    line(P, [0, 0, tz], [0, 0, tz + axis], colors.z, 2);
    label(P, [axis, 0, tz], "x", colors.x, 4, 4);
    label(P, [0, axis, tz], "y", colors.y, 4, 4);
    label(P, [0, 0, tz + axis], "z", colors.z, 4, 0);

    // Workspace box: floor tinted, edges drawn. When the working area is
    // smaller, the full box is drawn faint and dashed around it.
    const EDGES = [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]];
    if (!ws.is_full && ws.full) {
      const [fx0, fy0, fz0] = full.min, [fx1, fy1, fz1] = full.max;
      const f = (i) => [i & 1 ? fx1 : fx0, i & 2 ? fy1 : fy0, i & 4 ? fz1 : fz0];
      for (const [a, b] of EDGES) line(P, f(a), f(b), colors.muted, 1, [4, 4], 0.6);
    }
    poly(P, [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0]], { fill: colors.tool, alpha: 0.06, close: true });
    const c = (i) => [i & 1 ? x1 : x0, i & 2 ? y1 : y0, i & 4 ? z1 : z0];
    for (const [a, b] of EDGES) line(P, c(a), c(b), colors.ink, 1.25, null, 0.55);

    const target = data.target;
    const targetAlpha = target ? Math.max(0, 1 - Math.max(0, target.age - 0.5) / TARGET_FADE_S) : 0;
    if (tool) grounded(P, tool, tz, colors.tool);
    if (target && targetAlpha > 0 && target.accepted) grounded(P, target.accepted, tz, colors.target, targetAlpha);

    // The planned tool path of a clip, or the straight line of a /move, start to end.
    const path = data.clipPath || data.movePath;
    if (path && path.length > 1) {
      poly(P, path, { stroke: colors.path, width: 2, alpha: 0.8, dash: [6, 4] });
      dotAt(P, path[path.length - 1], 0.01, colors.path, { ring: true });
      const end = path[path.length - 1];
      const apart = !tool || Math.hypot(P(end)[0] - P(tool)[0], P(end)[1] - P(tool)[1]) > 30;
      if (apart) label(P, end, data.clipPath ? "clip end" : "move end", colors.path);
    }

    // Recent tool path, fading with age.
    const t = now / 1000;
    for (let i = 1; i < trail.length; i++) {
      const age = t - trail[i].t;
      line(P, trail[i - 1].p, trail[i].p, colors.tool, 3, null, Math.max(0, 0.9 * (1 - age / TRAIL_S)));
    }

    // The arm, far segments first.
    if (arm) {
      const segs = [];
      for (let i = 1; i < arm.length; i++) segs.push([arm[i - 1], arm[i], i]);
      segs.sort((a, b) => P(lerp(b[0], b[1], 0.5))[2] - P(lerp(a[0], a[1], 0.5))[2]);
      for (const [a, b, i] of segs) {
        const isTool = i === arm.length - 1;
        const s = P(lerp(a, b, 0.5));
        const width = Math.max(2, (isTool ? 0.03 : 0.07) * s[3]);
        line(P, a, b, isTool ? colors.ink : colors.muted, width, null, isTool ? 0.85 : 0.75);
      }
      for (let i = 1; i < arm.length - 1; i++) dotAt(P, arm[i], 0.035, colors.muted, { alpha: 0.9, minPx: 2 });
    }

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
    if (tool && data.axes) toolMark(P, tool, data.axes, colors.tool, 1);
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
      dotAt(P, tool, 0.016, colors.tool);
      label(P, tool, "tool", colors.tool);
    }

    return (
      moving || trail.length > 0 ||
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
    update(s) {
      data = {
        workspace: s.workspace,
        arm: s.arm,
        position: s.position,
        axes: s.axes,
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

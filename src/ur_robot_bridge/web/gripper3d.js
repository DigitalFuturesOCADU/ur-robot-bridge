// The Robotiq 2F-140 as flat-sided parts, for the 3D view.
// The outlines are traced from Robotiq's CAD and simplified. The fingers move
// on the gripper's real hinges, as in the station twin
// (tools/station-twin/rig_gripper.py): each is a parallelogram of two 100 mm
// arms, so the fingertip slides along an arc and never turns.

const Gripper3D = (() => {
  // Millimetres in the gripper's frame: z out along the tool, the fingers move in x.
  const MOUNT = 17; // from the robot's flange to the gripper's mounting face
  const ARM = 100; // hinge to hinge, both arms
  const OUTER = [30.6, 54.9]; // where the outer arm is hinged on the body
  const INNER = [12.7, 61.4];
  const CLOSED = Math.acos(-0.0534); // the arms' angle from x, closed
  const armAngle = (closed) => Math.acos(0.6466 - 0.7 * closed);

  const PALM = [[-37.6, 38], [-43.1, 53.9], [-41, 62.9], [-25.3, 84.5], [-15.7, 90.4], [15.7, 90.4], [25.2, 84.5], [41, 62.9], [43.1, 53.9], [37.6, 38]];
  // One finger's parts as they are when closed, on the +x side.
  const INNER_ARM = [[1.3, 160.9], [2.7, 165.2], [6.6, 167.3], [10.8, 166.3], [13.3, 162.5], [18.7, 60.9], [13, 55.4], [8.8, 56.8], [6.6, 61.1]];
  const OUTER_ARM = [[19.2, 154.3], [23.5, 160.6], [29.3, 161.3], [32.9, 158.5], [52.6, 94], [64.1, 76.4], [61.7, 70.5], [38, 53.7], [30.7, 60], [39.2, 68.5], [42.1, 86.7], [25.5, 141.2]];
  const KNUCKLE = [[0, 167.7], [3, 184.9], [6.6, 184.9], [18.1, 176.7], [19.9, 165], [30.1, 158.3], [30.4, 151.6], [24.2, 148.8], [4.5, 155.9]];
  const BACK = [[3, 184.9], [3, 233.3], [4.6, 233.3], [6.5, 231.2], [6.6, 184.9]];
  const PAD = [[0, 168], [0, 231.5], [1, 233.3], [3, 233.3], [3, 168]];

  // An outline in x and z, pushed through from y0 to y1.
  function prism(outline, y0, y1, kind) {
    const n = outline.length;
    const at = (p, y) => [p[0], y, p[1]];
    const faces = [outline.map((p) => at(p, y0)), outline.map((p) => at(p, y1))];
    for (let i = 0; i < n; i++) {
      const a = outline[i], b = outline[(i + 1) % n];
      faces.push([at(a, y0), at(b, y0), at(b, y1), at(a, y1)]);
    }
    return finish(faces, kind);
  }

  function cylinder(r, z0, z1, kind) {
    const ring = (z) => Array.from({ length: 20 }, (_, i) => [r * Math.cos((i * Math.PI) / 10), r * Math.sin((i * Math.PI) / 10), z]);
    const lo = ring(z0), hi = ring(z1);
    const faces = [lo, hi];
    for (let i = 0; i < 20; i++) faces.push([lo[i], lo[(i + 1) % 20], hi[(i + 1) % 20], hi[i]]);
    return finish(faces, kind, true);
  }

  // Give each face its outward normal. The first two faces are the ends.
  function finish(faces, kind, round = false) {
    const mid = (pts) => [0, 1, 2].map((k) => pts.reduce((s, p) => s + p[k], 0) / pts.length);
    const centre = mid([...faces[0], ...faces[1]]);
    const area = faces[0].reduce((s, p, i, f) => {
      const q = f[(i + 1) % f.length];
      return s + p[0] * q[2] - q[0] * p[2];
    }, 0);
    return faces.map((pts, i) => {
      const [a, b] = pts;
      const c = pts[pts.length - 1];
      const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
      const v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
      let n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
      const l = Math.hypot(...n) || 1;
      n = n.map((k) => k / l);
      const m = mid(pts);
      // Ends and round sides face away from the part's middle. The sides of an
      // outline face out by the way round it was drawn, as it may bend inward.
      const out = i < 2 || round
        ? n[0] * (m[0] - centre[0]) + n[1] * (m[1] - centre[1]) + n[2] * (m[2] - centre[2])
        : (n[0] * u[2] - n[2] * u[0]) * area;
      return { pts, n: out < 0 ? n.map((k) => -k) : n, kind, smooth: round && i > 1 };
    });
  }

  const BODY = [
    cylinder(37.5, -MOUNT, -1, "dark"),
    cylinder(37.6, 0, 38, "body"),
    prism(PALM, -11.5, 11.5, "body"),
  ];
  const FINGER = {
    inner: [prism(INNER_ARM, 12, 17.5, "dark"), prism(INNER_ARM, -17.5, -12, "dark")],
    outer: [prism(OUTER_ARM, -11.5, 11.5, "arm")],
    tip: [prism(KNUCKLE, -13.5, 13.5, "body"), prism(BACK, -10, 10, "arm"), prism(PAD, -10, 10, "pad")],
  };

  const mapPart = (part, point, normal) =>
    part.map((f) => ({ ...f, pts: f.pts.map(point), n: normal(f.n) }));

  // The gripper closed this much, 0 to 1, as faces with points in metres from
  // the robot's flange, z out. They come in four groups that flat planes keep
  // apart, so the view can draw them in the right order: the round base, then
  // the fingers and palm in three slices along y.
  function parts(model, closed) {
    const amount = Math.max(0, Math.min(1, closed));
    // The 2F-85 is drawn as a smaller 2F-140, opened to its own width.
    const small = model === "2F-85";
    const scale = small ? 0.7 : 1;
    const a = armAngle(small ? 1 - (1 - amount) * (85 / (0.7 * 140)) : amount);
    const turn = a - CLOSED; // from x toward z
    const c = Math.cos(turn), s = Math.sin(turn);
    const slide = [ARM * (Math.cos(a) - Math.cos(CLOSED)), ARM * (Math.sin(a) - Math.sin(CLOSED))];
    const metres = (p) => [(p[0] * scale) / 1000, (p[1] * scale) / 1000, (p[2] * scale + MOUNT) / 1000];
    const same = (n) => n;
    const base = [...mapPart(BODY[0], metres, same), ...mapPart(BODY[1], metres, same)];
    const slices = [[], mapPart(BODY[2], metres, same), []]; // -y, middle, +y
    for (const side of [1, -1]) {
      // The -x finger is the +x one turned half round the tool axis.
      const sided = (p) => [side * p[0], side * p[1], p[2]];
      const turned = (hinge) => (p) => {
        const x = p[0] - hinge[0], z = p[2] - hinge[1];
        return metres(sided([hinge[0] + c * x - s * z, p[1], hinge[1] + s * x + c * z]));
      };
      const spin = (n) => sided([c * n[0] - s * n[2], n[1], s * n[0] + c * n[2]]);
      FINGER.inner.forEach((part, i) => {
        slices[(i === 0) === (side > 0) ? 2 : 0].push(...mapPart(part, turned(INNER), spin));
      });
      for (const part of FINGER.outer) slices[1].push(...mapPart(part, turned(OUTER), spin));
      for (const part of FINGER.tip) {
        slices[1].push(...mapPart(part, (p) => metres(sided([p[0] + slide[0], p[1], p[2] + slide[1]])), sided));
      }
    }
    return { base, slices };
  }

  return { parts };
})();

// Status window for ur-robot-bridge. Polls /status and sends button presses
// to /api/. Plain JS, no framework.

const POLL_MS = 100;
const CONTROL = { "X-Bridge-Control": "1", "Content-Type": "application/json" };
const $ = (id) => document.getElementById(id);

let lastReceived = null;
let lastPollTime = null;
let rate = 0;
let lastClamped = 0;
let clampedUntil = 0;
let filterTouched = 0;
let failures = 0;

// Filter sliders use a log scale for the cutoff, since useful values span 0.05 to 10 Hz.
const CUTOFF = { min: 0.05, max: 10 };
const BETA = { min: 0, max: 10 };
const toCutoff = (t) => CUTOFF.min * Math.pow(CUTOFF.max / CUTOFF.min, t / 1000);
const fromCutoff = (v) => Math.round((1000 * Math.log(v / CUTOFF.min)) / Math.log(CUTOFF.max / CUTOFF.min));
const toBeta = (t) => (BETA.max * t) / 1000;
const fromBeta = (v) => Math.round((1000 * v) / BETA.max);

async function control(path, body) {
  try {
    const r = await fetch(path, { method: "POST", headers: CONTROL, body: JSON.stringify(body || {}) });
    const data = await r.json();
    $("control-reply").textContent = data.status || "";
    return data;
  } catch (e) {
    $("control-reply").textContent = "The bridge did not answer";
    return null;
  }
}

$("stop").addEventListener("click", () => control("/api/stop"));
$("resume").addEventListener("click", () => control("/api/resume"));
document.addEventListener("keydown", (e) => {
  // Space stops the arm, except while typing in a text field. Escape always does.
  const typing = e.target instanceof HTMLInputElement && e.target.type === "text";
  if (e.code === "Escape" || (e.code === "Space" && !typing)) {
    e.preventDefault();
    control("/api/stop");
  }
});

// Clips

const clipName = () => $("clip-name").value.trim();
const clipReplace = () => $("clip-replace").checked;
const clipSpeed = () => +$("clip-speed").value / 100;

$("record-hand").addEventListener("click", () =>
  control("/api/clip/record", { name: clipName(), freedrive: true, replace: clipReplace() }));
$("record-targets").addEventListener("click", () =>
  control("/api/clip/record", { name: clipName(), freedrive: false, replace: clipReplace() }));
$("record-save").addEventListener("click", () => control("/api/clip/save"));
$("record-discard").addEventListener("click", () => control("/api/clip/discard"));
$("save-pose").addEventListener("click", () => control("/api/clip/pose", { name: clipName(), replace: clipReplace() }));
$("clip-stop").addEventListener("click", () => control("/api/clip/stop"));
$("clip-speed").addEventListener("input", () => setText("clip-speed-value", clipSpeed().toFixed(2)));
setText("clip-speed-value", clipSpeed().toFixed(2));
$("clip-list").addEventListener("click", (e) => {
  const name = e.target.dataset && e.target.dataset.play;
  if (name) control("/api/clip/play", { name, speed: clipSpeed() });
});

function renderClips(s) {
  const c = s.clips;
  if (!c) return;
  setText("clip-folder", c.folder);
  const rec = c.recording;
  $("record-idle").hidden = !!rec;
  $("record-busy").hidden = !rec;
  if (rec) {
    const how = rec.freedrive ? "by hand" : "from targets";
    setText("record-text", rec.full
      ? `"${rec.name}" is full at ${rec.max_seconds} s`
      : `Recording "${rec.name}" ${how}: ${rec.seconds.toFixed(1)} of ${rec.max_seconds} s`);
  }
  const warning = $("record-warning");
  const left = rec && rec.left_box_at != null;
  warning.hidden = !left;
  if (left) setText("record-warning", `The tool left the box at ${rec.left_box_at.toFixed(1)} s. This recording will be refused. Discard it and record again inside the box.`);
  const blocked = s.latched || !!c.playing;
  for (const id of ["record-hand", "record-targets", "save-pose"]) $(id).disabled = blocked || !s.robot.connected;
  $("record-hand").disabled ||= s.mode === "follow" || s.mode === "approach";
  $("clip-stop").disabled = !c.playing;

  const p = c.playing;
  let playing = "";
  if (p) {
    playing = p.state === "preparing" ? `Getting ready: ${p.name}` : `${p.state === "approach" ? "Moving to the start of" : "Playing"} ${p.name}: ${p.elapsed.toFixed(1)} of ${p.seconds.toFixed(1)} s`;
    if (p.state === "playing") playing += `, at ${p.speed.toFixed(2)} speed${p.slowed_by ? ", slowed by " + p.slowed_by : ""}`;
  }
  setText("clip-playing", playing);

  const key = JSON.stringify([c.saved, p && p.name, blocked, s.robot.connected, !!rec]);
  const list = $("clip-list");
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  $("clip-empty").hidden = c.saved.length > 0;
  list.replaceChildren(...c.saved.map((item) => {
    const tr = document.createElement("tr");
    if (p && p.name === item.name) tr.className = "playing";
    const cells = [item.name, item.kind, item.kind === "clip" ? `${item.seconds.toFixed(1)} s` : "-"];
    for (const text of cells) tr.append(Object.assign(document.createElement("td"), { textContent: text }));
    const td = document.createElement("td");
    if (item.kind !== "damaged") {
      const b = Object.assign(document.createElement("button"), {
        type: "button", className: "action", textContent: item.kind === "pose" ? "Go" : "Play",
      });
      b.dataset.play = item.name;
      b.disabled = s.latched || !s.robot.connected || !!rec;
      td.append(b);
    }
    tr.append(td);
    return tr;
  }));
}

let filterTimer = null;
function sendFilter() {
  filterTouched = performance.now();
  showFilter(toCutoff(+$("min-cutoff").value), toBeta(+$("beta").value), null);
  clearTimeout(filterTimer);
  filterTimer = setTimeout(() => {
    control("/api/filter", { min_cutoff: round(toCutoff(+$("min-cutoff").value), 3), beta: round(toBeta(+$("beta").value), 3) });
  }, 150);
}
$("min-cutoff").addEventListener("input", sendFilter);
$("beta").addEventListener("input", sendFilter);

function round(v, digits) {
  const f = Math.pow(10, digits);
  return Math.round(v * f) / f;
}

function showFilter(minCutoff, beta, dCutoff) {
  $("min-cutoff-value").textContent = `${round(minCutoff, 3)} Hz`;
  $("beta-value").textContent = `${round(beta, 3)}`;
  const d = dCutoff == null ? $("filter-toml").dataset.dCutoff || "1.0" : dCutoff;
  $("filter-toml").dataset.dCutoff = d;
  $("filter-toml").textContent = `[filter]\nmin_cutoff = ${round(minCutoff, 3)}\nbeta = ${round(beta, 3)}\nd_cutoff = ${d}`;
}

function mm(v) {
  return `${Math.round(v * 1000) || 0} mm`;
}

function setText(id, text) {
  const el = $(id);
  if (el.textContent !== String(text)) el.textContent = text;
}

function render(s) {
  const robot = s.robot;
  setText("arm-name", robot.name);
  const where = robot.fake ? "Fake robot, nothing moves" : `${robot.target === "sim" ? "URSim" : "Robot"} at ${robot.address}`;
  setText("target", where);
  document.title = `${robot.name}: ${s.status_text}`;

  const link = $("link");
  link.textContent = robot.connected ? "Connected" : "Not connected";
  link.className = `pill ${robot.connected ? "ok" : "bad"}`;

  setText("status-text", s.status_text);
  const state = document.querySelector(".state");
  state.className = `state ${s.latched ? "stopped" : s.mode === "follow" ? "ok" : s.busy || s.mode === "record" ? "busy" : ""}`;
  let detail = "";
  if (s.latched) detail = "Targets are ignored until you press Resume or a sender sends /resume.";
  else if (s.mode === "approach") detail = "The sender should hold still until this says Following.";
  else if (s.mode === "clip") detail = "Targets are ignored while a clip plays. Send /clip/stop to stop it.";
  else if (s.mode === "record") detail = "Freedrive is on. Guide the arm by hand, then Save or Discard.";
  else if (s.mode === "idle") detail = "Send /target messages to move the arm.";
  setText("status-detail", detail);
  $("resume").disabled = !s.latched;

  setText("connected", robot.connected ? "Connected" : "Not connected");
  setText("robot-mode", robot.robot_mode.replaceAll("_", " "));
  setText("safety-status", robot.safety_status.replaceAll("_", " "));
  setText("stop-count", s.stop_count);
  setText("last-stop", s.last_stop_reason || "-");

  renderPosition(s);
  renderClips(s);

  const now = performance.now();
  const received = s.messages.received;
  if (lastReceived !== null && lastPollTime !== null && now > lastPollTime) {
    const instant = ((received - lastReceived) * 1000) / (now - lastPollTime);
    rate = rate * 0.8 + instant * 0.2;
  }
  lastReceived = received;
  lastPollTime = now;
  setText("rate", `${rate < 0.5 ? 0 : Math.round(rate)} /s`);

  const t = s.targets;
  setText("accepted", t.accepted);
  setText("clamped", t.clamped);
  setText("rejected", t.rejected);
  setText("ignored", t.ignored);
  setText("errors", s.messages.errors);
  setText("reject-reason", t.last_reject_reason ? `Last rejected: ${t.last_reject_reason}` : "");
  if (t.clamped !== lastClamped) {
    lastClamped = t.clamped;
    clampedUntil = now + 500;
  }

  if (now - filterTouched > 1000) {
    $("min-cutoff").value = fromCutoff(s.filter.min_cutoff);
    $("beta").value = fromBeta(s.filter.beta);
    showFilter(s.filter.min_cutoff, s.filter.beta, s.filter.d_cutoff);
  }

  if (s.server) {
    setText("ws-url", `ws://localhost:${s.server.http}/ws`);
    setText("osc-in", `${s.server.bind}:${s.server.osc_in}`);
    setText("osc-out", `${s.server.bind}:${s.server.osc_out}`);
    setText("clients", s.server.websocket_clients);
  }
  setText("servo", s.servo.running ? `${s.servo.rate_hz} Hz, ${s.servo.late_ticks} late` : "Not running");

  const warnings = $("warnings");
  const text = s.warnings.join("\n");
  if (warnings.dataset.text !== text) {
    warnings.dataset.text = text;
    warnings.replaceChildren(...s.warnings.map((w) => Object.assign(document.createElement("li"), { textContent: w })));
  }
}

function renderPosition(s) {
  const dot = $("map-dot");
  const ws = s.workspace;
  // Fit the box into the map, keeping its proportions. Screen up is +y.
  const w = ws.max[0] - ws.min[0];
  const h = ws.max[1] - ws.min[1];
  const scale = Math.min(160 / w, 100 / h);
  const bw = w * scale;
  const bh = h * scale;
  const bx = 100 - bw / 2;
  const by = 70 - bh / 2;
  const box = $("map-box");
  box.setAttribute("x", bx);
  box.setAttribute("y", by);
  box.setAttribute("width", bw);
  box.setAttribute("height", bh);
  // The base is at the origin. Say which side of the box it is on.
  const midY = (ws.min[1] + ws.max[1]) / 2;
  $("map-base").setAttribute("y", midY < 0 ? 12 : 158);

  if (!s.position || !s.normalized) {
    dot.setAttribute("visibility", "hidden");
    setText("position", "Position not available");
    setText("normalized", "");
    $("z-fill").style.height = "0";
    return;
  }
  const [nx, ny, nz] = s.normalized;
  const clamp = (v) => Math.max(0, Math.min(1, v));
  dot.setAttribute("visibility", "visible");
  dot.setAttribute("cx", bx + clamp(nx) * bw);
  dot.setAttribute("cy", by + (1 - clamp(ny)) * bh);
  dot.classList.toggle("clamped", performance.now() < clampedUntil);
  $("z-fill").style.height = `${clamp(nz) * 100}%`;
  const [x, y, z] = s.position;
  setText("position", `x ${mm(x)}  y ${mm(y)}  z ${mm(z)}`);
  setText("normalized", `normalized ${nx.toFixed(2)}, ${ny.toFixed(2)}, ${nz.toFixed(2)}`);
}

async function poll() {
  try {
    const r = await fetch("/status", { cache: "no-store" });
    render(await r.json());
    failures = 0;
  } catch (e) {
    failures += 1;
    if (failures > 5) {
      setText("status-text", "The bridge is not responding");
      $("link").textContent = "No bridge";
      $("link").className = "pill bad";
    }
  }
  setTimeout(poll, POLL_MS);
}

poll();

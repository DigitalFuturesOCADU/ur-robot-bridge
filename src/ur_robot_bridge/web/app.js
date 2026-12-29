// Status window for ur-robot-bridge. Polls /status and sends button presses
// to /api/. Plain JS, no framework.

const POLL_MS = 100;
const CONTROL = { "X-Bridge-Control": "1", "Content-Type": "application/json" };
const $ = (id) => document.getElementById(id);

let lastReceived = null;
let lastPollTime = null;
let rate = 0;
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
// Resume is not on HTTP. Only the bridge's own window can call it, through
// pywebview, so no sketch or other program can clear a stop made here.
$("resume").addEventListener("click", async () => {
  const api = window.pywebview && window.pywebview.api;
  if (!api || !api.resume) {
    $("control-reply").textContent = "Resume works only in the bridge's own window.";
    return;
  }
  try {
    const data = await api.resume();
    $("control-reply").textContent = data.status || "";
  } catch (e) {
    $("control-reply").textContent = "The bridge did not answer";
  }
});
document.addEventListener("keydown", (e) => {
  // Space stops the arm, except while typing in a text field. Escape always does.
  const typing = e.target instanceof HTMLInputElement && e.target.type === "text";
  if (e.code === "Escape" || (e.code === "Space" && !typing)) {
    e.preventDefault();
    control("/api/stop");
  }
});

// Gripper

$("grip-open").addEventListener("click", () => control("/api/gripper", { closed: 0 }));
$("grip-close").addEventListener("click", () => control("/api/gripper", { closed: 1 }));
$("grip-activate").addEventListener("click", () => control("/api/gripper/activate"));
let gripTouched = 0;
$("grip-to").addEventListener("input", () => {
  gripTouched = performance.now();
  setText("grip-to-value", `${$("grip-to").value}%`);
});
$("grip-to").addEventListener("change", () => {
  gripTouched = performance.now();
  control("/api/gripper", { closed: Number($("grip-to").value) / 100 });
});

function renderGripper(s) {
  const g = s.gripper;
  $("gripper-card").hidden = !g;
  if (!g) return;
  setText("gripper-model", g.model);
  setText("gripper-text", g.text);
  setText("grip-speed", `${Math.round(g.max_speed * 100)} cm/s`);
  setText("grip-force", `${Math.round(g.max_force)} N`);
  const ready = g.found && g.active && !g.fault;
  $("grip-fill").style.width = `${g.found ? g.closed * 100 : 0}%`;
  $("grip-goal").style.left = `calc(${g.requested * 100}% - 1px)`;
  setText("grip-amount", g.found ? `${Math.round(g.closed * 100)}% closed` : "");
  for (const id of ["grip-open", "grip-close", "grip-to"]) $(id).disabled = !ready;
  const needsActivate = g.found && (!g.active || g.fault);
  $("grip-activate").hidden = !needsActivate;
  $("grip-activate-note").hidden = !needsActivate;
  if (performance.now() - gripTouched > 1500) {
    $("grip-to").value = Math.round(g.requested * 100);
    setText("grip-to-value", `${Math.round(g.requested * 100)}%`);
  }
}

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
  const look = e.target.dataset && e.target.dataset.preview;
  if (look) openPreview(look);
  const text = e.target.dataset && e.target.dataset.copy;
  if (text) copyText(text);
});

// Preview: the planned motion, drawn by a see-through arm. Nothing moves.
let preview = null; // what the bridge planned, while the panel is open

async function openPreview(name) {
  const data = await control("/api/clip/preview", { name, speed: clipSpeed() });
  if (!data) return;
  closePreview();
  $("preview").hidden = false;
  $("preview").scrollIntoView({ block: "nearest" });
  const p = data.ok ? data.preview : null;
  for (const id of ["preview-replay", "preview-time", "preview-clock", "preview-play"]) $(id).hidden = !p;
  if (!p) {
    setText("preview-text", `No preview. ${data.status}`);
    return;
  }
  preview = p;
  setText("preview-text", previewText(p));
  setText("preview-play", p.kind === "pose" ? "Go on the arm" : "Play on the arm");
  View3D.preview(p, showPreviewTime);
}

function previewText(p) {
  if (p.seconds < 0.05) return `"${p.name}": the arm is already there.`;
  const s = (v) => `${v.toFixed(1)} s`;
  let text = `"${p.name}": `;
  if (p.kind === "pose") text += `${s(p.seconds)} to get there.`;
  else {
    text += p.approach_seconds > 0 ? `${s(p.approach_seconds)} to reach its start, then ` : "";
    text += `${s(p.seconds - p.approach_seconds)} at ${p.speed.toFixed(2)} of recorded speed`;
    text += p.slowed_by ? `, slowed by ${p.slowed_by}.` : ".";
  }
  text += ` The tool goes fastest at ${s(p.top_speed_at)}, ${one(p.top_speed * 100)} cm/s.`;
  return `${text} Nearest the table: ${p.clearance_part}, ${one(p.clearance * 100)} cm above it.`;
}

function showPreviewTime(t) {
  $("preview-time").value = preview.seconds ? Math.round((1000 * t) / preview.seconds) : 0;
  setText("preview-clock", `${t.toFixed(1)} of ${preview.seconds.toFixed(1)} s`);
}

function closePreview() {
  preview = null;
  $("preview").hidden = true;
  View3D.preview(null);
}

// The plan starts from where the arm was. Once the arm moves it no longer holds.
function checkPreview(s) {
  if (!preview || !s.arm) return;
  const was = preview.frames[0].arm;
  const moved = s.arm.some((p, i) => Math.hypot(p[0] - was[i][0], p[1] - was[i][1], p[2] - was[i][2]) > 0.005);
  if (moved || (s.clips && s.clips.playing)) closePreview();
  else $("preview-play").disabled = s.latched || !s.robot.connected || !!s.clips.recording;
}

$("preview-replay").addEventListener("click", () => View3D.previewAt(0, true));
$("preview-time").addEventListener("input", () => View3D.previewAt((preview.seconds * $("preview-time").value) / 1000, false));
$("preview-play").addEventListener("click", () => control("/api/clip/play", { name: preview.name, speed: clipSpeed() }));
$("preview-close").addEventListener("click", closePreview);
$("clip-speed").addEventListener("change", () => { if (preview) openPreview(preview.name); });

// A saved pose or clip end, in cm and degrees, and as a /move message.
const one = (v) => (Math.round(v * 10) / 10 || 0).toString();
function whereText(item) {
  if (!item.end) return "-";
  const p = item.end.slice(0, 3).map((v) => one(v * 100)).join(", ");
  const a = (item.angles || [0, 0, 0]).map((r) => `${Math.round((r * 180) / Math.PI) || 0}°`);
  return `[${p}]  yaw ${a[0]} tilt ${a[1]}, ${a[2]}`;
}
function moveText(item) {
  const p = item.end.slice(0, 3).map((v) => one(v * 100));
  const a = (item.angles || [0, 0, 0]).map((r) => one((r * 180) / Math.PI));
  return `/move ${p.join(" ")} ${a.join(" ")}`;
}
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (e) {
    const area = Object.assign(document.createElement("textarea"), { value: text });
    document.body.append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  setText("copy-reply", `Copied: ${text}`);
}

// Try a point: one /move, sent the way a sketch would send it.
let tryFilled = false;
let lastTool = null;
const tryIds = ["try-x", "try-y", "try-z", "try-yaw"];
function tryArgs() {
  const [x, y, z, yaw] = tryIds.map((id) => $(id).value.trim());
  const speed = $("try-speed").value;
  if ([x, y, z].some((v) => v === "" || !isFinite(+v))) return null;
  const args = [+x, +y, +z];
  if (yaw !== "" || speed !== "") args.push(yaw === "" ? 0 : +yaw);
  if (speed !== "") args.push(+speed);
  return args.some((v) => !isFinite(v)) ? null : args;
}
function showTry() {
  const args = tryArgs();
  setText("try-message", args ? `/move ${args.join(" ")}` : "/move needs x, y and z");
  $("try-send").disabled = !args;
}
function fillTryFromTool() {
  if (!lastTool) return;
  ["try-x", "try-y", "try-z"].forEach((id, i) => ($(id).value = one(lastTool[i] * 100)));
  tryFilled = true;
  showTry();
}
for (const id of [...tryIds, "try-speed"]) $(id).addEventListener("input", showTry);
$("try-here").addEventListener("click", fillTryFromTool);
$("try-send").addEventListener("click", () => {
  const args = tryArgs();
  if (args) control("/api/move", { args });
});

// Working area: a smaller box inside the config's box. Set through pywebview
// only, like Resume, so only a person at the window can make it larger again.
const areaIds = ["area-x0", "area-y0", "area-z0", "area-x1", "area-y1", "area-z1"];
let areaTouched = false;
areaIds.forEach((id) => $(id).addEventListener("input", () => { areaTouched = true; }));
async function areaCall(name, ...args) {
  const api = window.pywebview && window.pywebview.api;
  if (!api || !api[name]) {
    $("control-reply").textContent = "The working area is set only in the bridge's own window. Sketches use /workspace/set.";
    return;
  }
  const r = await api[name](...args);
  $("control-reply").textContent = r.status;
  if (r.ok) areaTouched = false;
}
$("area-set").addEventListener("click", () => {
  const v = areaIds.map((id) => $(id).value.trim());
  if (v.some((x) => x === "" || !isFinite(+x))) {
    $("control-reply").textContent = "The working area needs six numbers in cm";
    return;
  }
  areaCall("set_working_area", v.map(Number));
});
$("area-full").addEventListener("click", () => areaCall("full_working_area"));
function renderArea(w) {
  const editing = areaTouched || areaIds.includes(document.activeElement && document.activeElement.id);
  if (!editing) [...w.min, ...w.max].forEach((v, i) => ($(areaIds[i]).value = one(v * 100)));
  const full = w.full;
  setText("area-text", w.is_full
    ? "The working area is the full box."
    : `Smaller than the full box, which runs from [${cmList(full.min)}] to [${cmList(full.max)}] cm.`);
}

// Phones. Everything here goes through pywebview, like Resume, so no page or
// program can let phones in or give itself a turn.
let phones = null;
let phonesPageTouched = false;
async function phoneCall(name, ...args) {
  const api = window.pywebview && window.pywebview.api;
  if (!api || !api[name]) {
    setText("control-reply", "Phones are managed only in the bridge's own window.");
    return null;
  }
  const r = await api[name](...args);
  setText("control-reply", r.status);
  return r;
}
document.querySelectorAll("[data-listen]").forEach((b) =>
  b.addEventListener("click", () => phoneCall("listen_to", b.dataset.listen)));
$("phones-open").addEventListener("click", () => phoneCall("phones_open"));
$("phones-close").addEventListener("click", () => phoneCall("phones_close"));
$("phones-first").addEventListener("change", (e) => phoneCall("phones_first_touch", e.target.checked));
$("phones-copy").addEventListener("click", async () => {
  await copyText(phones.link);
  setText("control-reply", "Link copied");
});
$("phones-page").addEventListener("input", () => { phonesPageTouched = true; });
async function setPhonesPage() {
  const r = await phoneCall("phones_page", $("phones-page").value);
  if (r && r.ok) phonesPageTouched = false;
}
$("phones-page-set").addEventListener("click", setPhonesPage);
$("phones-page").addEventListener("keydown", (e) => { if (e.key === "Enter") setPhonesPage(); });

function drawCode(link) {
  const box = $("phones-qr");
  if (box.dataset.link === (link || "")) return;
  box.dataset.link = link || "";
  if (!link) return box.replaceChildren();
  const code = qrcode(0, "M");
  code.addData(link);
  code.make();
  box.innerHTML = code.createSvgTag({ cellSize: 4, margin: 16, scalable: true });
}

function phoneRow(m) {
  const row = document.createElement("tr");
  const name = Object.assign(document.createElement("td"), { textContent: m.name });
  const what = Object.assign(document.createElement("td"), { textContent: m.driving ? "Driving" : m.asking ? "Asks for a turn" : "" });
  const act = document.createElement("td");
  const button = Object.assign(document.createElement("button"), { type: "button", className: "action", textContent: m.driving ? "Take back" : "Give turn" });
  button.addEventListener("click", () => (m.driving ? phoneCall("phones_take_back") : phoneCall("phones_give", m.id)));
  act.append(button);
  row.append(name, what, act);
  return row;
}

function renderPhones(s) {
  phones = s.server && s.server.phones;
  $("phones-card").hidden = !phones;
  if (!phones) return;
  document.querySelectorAll("[data-listen]").forEach((b) => {
    b.classList.toggle("on", b.dataset.listen === s.listening);
    b.disabled = b.dataset.listen === "phones" && !phones.open;
  });
  $("phones-closed").hidden = phones.open;
  $("phones-room").hidden = !phones.open;
  if (!phonesPageTouched && document.activeElement !== $("phones-page")) $("phones-page").value = phones.page;
  if (!phones.open) return drawCode(null);
  drawCode(phones.connected ? phones.link : null);
  $("phones-copy").disabled = !phones.link;
  setText("phones-name", phones.short);
  setText("phones-link", !phones.connected ? "Connecting to the phone server" : !phones.link ? "Set the page the code opens, below."
    : phones.page_local ? "This page is only on this laptop, so a phone cannot open it. Use Copy link here." : "");
  const driver = phones.members.find((m) => m.driving);
  setText("phones-driver", s.listening !== "phones" ? "Phones are ignored while the bridge listens to this laptop."
    : driver ? `${driver.name} is driving.` : "Nobody is driving.");
  if (document.activeElement !== $("phones-first")) $("phones-first").checked = phones.first_touch;
  $("phones-empty").hidden = phones.members.length > 0;
  const list = $("phones-list"), key = JSON.stringify(phones.members);
  if (list.dataset.key !== key) {
    list.dataset.key = key;
    list.replaceChildren(...phones.members.map(phoneRow));
  }
}

// Looking: the look axis and the held object's length.
let lookAxis = null;
let lookLengthTouched = false;
document.querySelectorAll("[data-axis]").forEach((b) =>
  b.addEventListener("click", () => control("/api/look/axis", { args: [b.dataset.axis] })));
$("look-length").addEventListener("input", () => { lookLengthTouched = true; });
$("look-set").addEventListener("click", async () => {
  const v = $("look-length").value.trim();
  if (v === "" || !isFinite(+v) || +v < 0) {
    $("control-reply").textContent = "The object length is a number of cm, 0 or more";
    return;
  }
  await control("/api/look/axis", { args: [lookAxis || "+z", +v] });
  lookLengthTouched = false;
});
function renderLook(s) {
  const look = s.look;
  if (!look) return;
  lookAxis = look.axis;
  document.querySelectorAll("[data-axis]").forEach((b) => b.classList.toggle("on", b.dataset.axis === look.axis));
  if (!lookLengthTouched && document.activeElement !== $("look-length")) $("look-length").value = one(look.length * 100);
  let text = `Axis ${look.axis}, object ${one(look.length * 100)} cm. Line from ${one(look.pivot_height * 100)} cm above the base.`;
  const last = look.last;
  if (last && last.age < 5) {
    text += ` Looking at [${last.point.map((v) => one(v * 100)).join(", ")}] cm from ${one(last.distance * 100)} cm`;
    if (last.notes.length) text += `, ${last.notes.join(", ")}`;
    text += ".";
  }
  setText("look-text", text);
}

// Last messages
function renderRecent(s) {
  const rows = s.recent || [];
  $("recent-empty").hidden = rows.length > 0;
  $("recent-list").replaceChildren(...rows.map((r) => {
    const tr = document.createElement("tr");
    if (/^(Error|Refused|Cannot|Ignored)/.test(r.result)) tr.className = "bad";
    const age = Object.assign(document.createElement("td"), { textContent: r.age < 1 ? "now" : `${Math.round(r.age)} s` });
    const msg = Object.assign(document.createElement("td"), { className: "mono msg", textContent: `${r.address} ${r.args.join(" ")}` });
    if (r.count > 1) msg.append(Object.assign(document.createElement("span"), { className: "muted", textContent: `  ×${r.count}` }));
    if (r.source !== "sender") msg.append(Object.assign(document.createElement("span"), { className: "from", textContent: r.source }));
    const what = Object.assign(document.createElement("td"), { textContent: r.result });
    tr.append(age, msg, what);
    return tr;
  }));
}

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
    const cells = [item.name, item.kind, whereText(item), item.kind === "clip" ? `${item.seconds.toFixed(1)} s` : "-"];
    for (const text of cells) tr.append(Object.assign(document.createElement("td"), { textContent: text }));
    tr.children[2].className = "mono";
    const td = document.createElement("td");
    if (item.kind === "pose" && item.end) {
      const c = Object.assign(document.createElement("button"), { type: "button", className: "action", textContent: "Copy /move" });
      c.dataset.copy = moveText(item);
      c.title = c.dataset.copy;
      td.append(c, " ");
    }
    if (item.kind !== "damaged") {
      const b = Object.assign(document.createElement("button"), {
        type: "button", className: "action", textContent: item.kind === "pose" ? "Go" : "Play",
      });
      b.dataset.play = item.name;
      b.disabled = s.latched || !s.robot.connected || !!rec;
      const v = Object.assign(document.createElement("button"), { type: "button", className: "action", textContent: "Preview" });
      v.dataset.preview = item.name;
      v.disabled = !s.robot.connected || !!rec || !!p;
      td.append(v, " ", b);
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

// /status is in metres and radians. The window shows centimetres and degrees.
function cm(v) {
  return `${(Math.round(v * 1000) / 10 || 0).toFixed(1)} cm`;
}

function cmList(p) {
  return p.map((v) => (Math.round(v * 1000) / 10 || 0).toFixed(1)).join(", ");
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
  const amber = s.busy || s.mode === "record" || s.mode === "paused";
  state.className = `state ${s.latched ? "stopped" : s.mode === "follow" ? "ok" : amber ? "busy" : ""}`;
  let detail = "";
  if (s.latched && robot.connected && robot.has_control === false) detail = "Jog on the pendant, and press Save pose here, as you like. Resume hands control back to the bridge, without moving the arm.";
  else if (s.latched && s.sender_can_resume) detail = "A sender sent /stop. Targets are ignored until you press Resume or the sender sends /resume.";
  else if (s.latched) detail = "Targets are ignored until you press Resume. Only this window can clear this stop.";
  else if (s.mode === "approach") detail = "The sender should hold still until this says Following.";
  else if (s.mode === "move") detail = "Going to one point in a straight line, then stopping there. Stop halts it.";
  else if (s.mode === "clip") detail = "Targets are ignored while a clip plays. Send /clip/stop to stop it.";
  else if (s.mode === "record") detail = "Freedrive is on. Guide the arm by hand, then Save or Discard.";
  else if (s.mode === "paused") detail = "The sender went quiet. The arm moves again by itself when targets come back. Press Stop to keep it still.";
  else if (s.mode === "idle") detail = "Send /move x y z to go to a point, or stream /target x y z to follow.";
  setText("status-detail", detail);
  $("resume").disabled = !s.latched;
  const slider = robot.connected ? robot.speed_fraction : 1;
  const sliderNote = $("slider-warning");
  sliderNote.hidden = !(slider < 0.99);
  setText("slider-warning", `The pendant's speed slider is at ${Math.round(slider * 100)}%. The bridge does not slow down with it, and the arm trails further behind. Set it to 100%.`);

  setText("connected", robot.connected ? "Connected" : "Not connected");
  setText("robot-mode", robot.robot_mode.replaceAll("_", " "));
  setText("safety-status", robot.safety_status.replaceAll("_", " "));
  setText("stop-count", s.stop_count);
  setText("last-stop", s.last_stop_reason || "-");

  renderPosition(s);
  renderClips(s);
  renderGripper(s);
  renderLook(s);
  renderPhones(s);
  renderRecent(s);
  if (!tryFilled && s.position) fillTryFromTool();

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
  setText("moves", t.moves);
  setText("accepted", t.accepted);
  setText("clamped", t.clamped);
  setText("rejected", t.rejected);
  setText("ignored", t.ignored);
  setText("errors", s.messages.errors);
  setText("reject-reason", t.last_reject_reason ? `Last rejected: ${t.last_reject_reason}` : "");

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

function angleText(a) {
  if (!a) return "";
  const d = (r) => `${Math.round((r * 180) / Math.PI)}°`;
  return `   yaw ${d(a[0])}  tilt ${d(a[1])}, ${d(a[2])}`;
}

// What the pendant's Move screen shows with Feature: Base. Millimetres, and the
// rotation vector in degrees. The bridge itself uses cm, yaw and tilt.
function pendantText(pose) {
  if (!pose) return "Pendant -";
  const mm = (v) => (Math.round(v * 10000) / 10 || 0).toFixed(1);
  const deg = (v) => ((Math.round((v * 1800) / Math.PI) / 10) || 0).toFixed(1);
  return `Pendant (Base)   X ${mm(pose[0])}  Y ${mm(pose[1])}  Z ${mm(pose[2])} mm   RX ${deg(pose[3])}°  RY ${deg(pose[4])}°  RZ ${deg(pose[5])}°`;
}

function renderPosition(s) {
  View3D.update(s);
  checkPreview(s);
  if (!s.position) {
    setText("position", "Tool position not available");
  } else {
    const [x, y, z] = s.position;
    setText("position", `Tool   x ${cm(x)}  y ${cm(y)}  z ${cm(z)}${angleText(s.angles)}`);
  }
  setText("pendant-readout", pendantText(s.pose));
  lastTool = s.position;
  const w = s.workspace;
  const what = w.is_full ? "Box" : "Working area";
  setText("box-readout", `${what} from [${cmList(w.min)}] to [${cmList(w.max)}] cm. Send /move x y z in cm to go to a point, or stream /target x y z.`);
  renderArea(w);
  const t = s.target;
  let text = "Target -";
  if (t && t.age < 5) {
    const p = t.accepted || t.requested;
    text = `Target x ${cm(p[0])}  y ${cm(p[1])}  z ${cm(p[2])}${angleText(t.angles)}`;
    const anglesHeld = t.angles_requested.some((a, i) => Math.abs(a - t.angles[i]) > 1e-4);
    if (!t.accepted) text += "  rejected";
    else if (Math.hypot(t.requested[0] - p[0], t.requested[1] - p[1], t.requested[2] - p[2]) > 0.001 || anglesHeld) text += "  clamped";
  }
  setText("target-readout", text);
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

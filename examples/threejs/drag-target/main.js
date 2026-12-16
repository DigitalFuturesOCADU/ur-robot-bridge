// Drag a target: a three.js sender for ur-robot-bridge.
//
// Drag the orange sphere with the arrows. While Drive is ticked, the page
// streams its position as /target, and the green sphere shows where the tool
// is. The grey box is the working area the bridge reports.
//
// Two frames meet here. three.js is right-handed with Y up. The robot's base
// frame is right-handed with Z up, in centimetres. One three.js unit is 1 cm,
// and toThree() and toRobot() below are the only places that convert.

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { TransformControls } from "three/addons/controls/TransformControls.js";
import { CSS2DRenderer, CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";

const BRIDGE_URL = "ws://localhost:8765/ws";
const SEND_EVERY_MS = 33;   // at most about 30 targets a second
const MAX_STEP_CM = 2;      // the bridge refuses jumps over 5 cm, so a fast drag is sent in steps

// Robot (x, y, z) in cm to a three.js position, and back.
function toThree(x, y, z) {
  return new THREE.Vector3(x, z, -y);
}
function toRobot(v) {
  return { x: v.x, y: -v.z, z: v.y };
}

// The working area in cm. The bridge sends the real one when the page connects.
let boxMin = [-40, -90, 15];
let boxMax = [40, -40, 65];

let socket;
let connected = false;
let robot = null;      // latest /state: { x, y, z, mode, busy }
let status = "";       // latest /status text
let touched = false;   // has the person dragged the target yet?
let sent = null;       // the last point sent, in cm
let lastSent = 0;

// Scene, camera, renderers

const scene = new THREE.Scene();
scene.background = new THREE.Color(0xf3f4f1);
scene.add(new THREE.HemisphereLight(0xffffff, 0x999999, 2));
const sun = new THREE.DirectionalLight(0xffffff, 1.5);
sun.position.set(100, 200, 150);
scene.add(sun);

const camera = new THREE.PerspectiveCamera(45, innerWidth / innerHeight, 1, 3000);
camera.position.set(90, 120, 200);

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(devicePixelRatio);
renderer.setSize(innerWidth, innerHeight);
document.body.appendChild(renderer.domElement);

// Draws the axis labels as HTML on top of the canvas.
const labels = new CSS2DRenderer();
labels.setSize(innerWidth, innerHeight);
labels.domElement.className = "labels";
document.body.appendChild(labels.domElement);

addEventListener("resize", () => {
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight);
  labels.setSize(innerWidth, innerHeight);
});

// The floor at the robot's base height, with 10 cm squares.
scene.add(new THREE.GridHelper(200, 20, 0xc8c8c4, 0xdcdcd8));

// The robot's base, at the origin, and its axes.
const base = new THREE.Mesh(
  new THREE.CylinderGeometry(9, 9, 4, 32),
  new THREE.MeshStandardMaterial({ color: 0x777777 }),
);
base.position.y = 2;
scene.add(base);

function addAxis(name, x, y, z, color) {
  const end = toThree(x, y, z);
  scene.add(new THREE.ArrowHelper(end.clone().normalize(), new THREE.Vector3(), end.length(), color, 4, 2.5));
  const el = document.createElement("div");
  el.className = "axis";
  el.textContent = name;
  el.style.color = `#${color.toString(16).padStart(6, "0")}`;
  const label = new CSS2DObject(el);
  label.position.copy(end.multiplyScalar(1.2));
  scene.add(label);
}
// Same colours as the drag arrows: red x, green z (up), blue y.
addAxis("robot +x", 25, 0, 0, 0xc0392b);
addAxis("robot +y", 0, 25, 0, 0x2f5fb3);
addAxis("robot +z", 0, 0, 25, 0x27864a);

// The working area, drawn as box edges.
const boxLines = new THREE.LineSegments(
  new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)),
  new THREE.LineBasicMaterial({ color: 0x555555 }),
);
scene.add(boxLines);

// The target you drag, and the tool from /state.
const target = new THREE.Mesh(
  new THREE.SphereGeometry(2.5, 24, 16),
  new THREE.MeshStandardMaterial({ color: 0xc8501a }),
);
scene.add(target);

const tool = new THREE.Mesh(
  new THREE.SphereGeometry(2, 24, 16),
  new THREE.MeshStandardMaterial({ color: 0x1f6f6b }),
);
tool.visible = false;
scene.add(tool);

// Controls: orbit the camera with the mouse, drag the target with the arrows.
const orbit = new OrbitControls(camera, renderer.domElement);
const drag = new TransformControls(camera, renderer.domElement);
drag.setMode("translate");
drag.attach(target);
scene.add(drag.getHelper());
drag.addEventListener("dragging-changed", (e) => { orbit.enabled = !e.value; });
drag.addEventListener("objectChange", () => {
  touched = true;
  clampToBox(target.position);
});

function setBox(min, max) {
  boxMin = min;
  boxMax = max;
  const a = toThree(...min);
  const b = toThree(...max);
  boxLines.position.copy(a.clone().add(b).multiplyScalar(0.5));
  boxLines.scale.set(Math.abs(b.x - a.x), Math.abs(b.y - a.y), Math.abs(b.z - a.z));
  orbit.target.copy(boxLines.position);
  clampToBox(target.position);
}
setBox(boxMin, boxMax);
target.position.copy(boxLines.position);

// Keep a three.js position inside the box, working in robot cm.
function clampToBox(v) {
  const p = toRobot(v);
  const clamp = (n, i) => Math.min(Math.max(n, boxMin[i]), boxMax[i]);
  v.copy(toThree(clamp(p.x, 0), clamp(p.y, 1), clamp(p.z, 2)));
}

// Drive, Stop and the status text

const driveBox = document.getElementById("drive");
const info = document.getElementById("info");

driveBox.addEventListener("change", () => {
  // A far first target starts a slow approach from where the tool is.
  sent = driveBox.checked ? toRobot(target.position) : null;
});
document.getElementById("stop").addEventListener("click", stopArm);
// Resume clears only a stop this page made. A stop pressed in the bridge's
// window, or one from the robot, is cleared in the window.
document.getElementById("resume").addEventListener("click", () => send("/resume"));

// Space stops. Catch it on key up too, so it never ticks a focused checkbox.
for (const type of ["keydown", "keyup"]) {
  addEventListener(type, (e) => {
    if (e.code !== "Space") return;
    e.preventDefault();
    if (type === "keydown") stopArm();
  });
}

function stopArm() {
  driveBox.checked = false;
  sent = null;
  send("/stop");
}

function distance(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
}

// Move `from` toward `to` by at most `step` cm.
function stepToward(from, to, step) {
  const d = distance(from, to);
  if (d <= step) return { ...to };
  const k = step / d;
  return { x: from.x + (to.x - from.x) * k, y: from.y + (to.y - from.y) * k, z: from.z + (to.z - from.z) * k };
}

function sendTarget(now) {
  if (!driveBox.checked || !connected || !sent || now - lastSent < SEND_EVERY_MS) return;
  if (robot && robot.mode === "stopped") return;   // the bridge ignores targets while stopped
  const wanted = toRobot(target.position);
  const moved = distance(sent, wanted) > 0.01;
  // Keep sending while the tool is still on its way, or the arm pauses short.
  const onTheWay = robot && distance(robot, sent) > 0.5;
  if (!moved && !onTheWay) return;
  sent = stepToward(sent, wanted, MAX_STEP_CM);
  lastSent = now;
  send("/target", [sent.x, sent.y, sent.z]);
}

function showInfo() {
  const f = (n) => n.toFixed(1);
  const t = toRobot(target.position);
  const lines = [connected ? "Connected to the bridge" : "Not connected. Is UR Robot Bridge open?"];
  if (robot) lines.push(`Mode: ${robot.mode}${robot.busy ? " (busy)" : ""}   Tool at ${f(robot.x)}, ${f(robot.y)}, ${f(robot.z)} cm`);
  lines.push(`Target at ${f(t.x)}, ${f(t.y)}, ${f(t.z)} cm`);
  lines.push(`Box: x ${boxMin[0]} to ${boxMax[0]}, y ${boxMin[1]} to ${boxMax[1]}, z ${boxMin[2]} to ${boxMax[2]} cm`);
  lines.push(status);
  info.textContent = lines.join("\n");
}

function animate(now) {
  sendTarget(now);
  showInfo();
  orbit.update();
  renderer.render(scene, camera);
  labels.render(scene, camera);
}
renderer.setAnimationLoop(animate);

// Talking to the bridge

function connect() {
  socket = new WebSocket(BRIDGE_URL);
  socket.onopen = () => { connected = true; };
  socket.onclose = () => {
    connected = false;
    setTimeout(connect, 1000);   // try again every second
  };
  socket.onmessage = (event) => {
    const { address, args } = JSON.parse(event.data);
    if (address === "/state") {
      const [x, y, z, mode, busy] = args;
      robot = { x, y, z, mode, busy: busy === 1 };
      tool.position.copy(toThree(x, y, z));
      tool.visible = true;
      // Until the person drags it, the target waits at the tool, so ticking
      // Drive does not send the arm anywhere.
      if (!touched) target.position.copy(tool.position);
    } else if (address === "/status") {
      status = args[0];
    } else if (address === "/workspace") {
      setBox(args.slice(0, 3), args.slice(3, 6));
    }
  };
}
connect();

function send(address, args = []) {
  if (connected) socket.send(JSON.stringify({ address, args }));
}

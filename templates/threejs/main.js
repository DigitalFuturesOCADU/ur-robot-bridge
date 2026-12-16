// UR Robot Bridge starter for three.js.
//
// Change nextTarget() to make your own motion. Everything else connects to the
// bridge, draws the working area and the tool, and gives you Stop and Resume buttons.
//
// Positions you send are in centimetres in the robot's base frame, which has
// Z up. three.js has Y up. One three.js unit is 1 cm, and toThree() and
// toRobot() are the only places that convert.

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { CSS2DRenderer, CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";

const BRIDGE_URL = "ws://localhost:8765/ws";
const SEND_EVERY_MS = 33;   // about 30 targets a second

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
let robot = null;      // latest /state: { x, y, z, mode, busy, yaw, tiltX, tiltY }
let status = "";       // latest /status text
let driveStart = 0;    // when Drive was ticked, in ms
let lastSent = 0;

// Your motion goes here. Return a point in cm, { x, y, z }, optionally with
// yaw, tiltX and tiltY in degrees. Return null to send nothing, and the arm
// pauses a quarter of a second later. t is seconds since Drive was ticked.
//
// Keep each step small: the bridge refuses a jump of more than 5 cm between
// two targets. A first point far from the tool starts a slow approach.
//
// This one draws a slow circle in the middle of the box, once every 30 s.
function nextTarget(t) {
  const centre = [0, 1, 2].map((i) => (boxMin[i] + boxMax[i]) / 2);
  const radius = 0.3 * Math.min(boxMax[0] - boxMin[0], boxMax[1] - boxMin[1]);
  const angle = (2 * Math.PI * t) / 30;
  return {
    x: centre[0] + radius * Math.cos(angle),
    y: centre[1] + radius * Math.sin(angle),
    z: centre[2],
  };
}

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

const labels = new CSS2DRenderer();   // axis labels as HTML over the canvas
labels.setSize(innerWidth, innerHeight);
labels.domElement.className = "labels";
document.body.appendChild(labels.domElement);

const orbit = new OrbitControls(camera, renderer.domElement);

addEventListener("resize", () => {
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight);
  labels.setSize(innerWidth, innerHeight);
});

// The floor at the robot's base height, with 10 cm squares, and the base.
scene.add(new THREE.GridHelper(200, 20, 0xc8c8c4, 0xdcdcd8));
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
addAxis("robot +x", 25, 0, 0, 0xc0392b);
addAxis("robot +y", 0, 25, 0, 0x2f5fb3);
addAxis("robot +z", 0, 0, 25, 0x27864a);

// The working area, drawn as box edges.
const boxLines = new THREE.LineSegments(
  new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)),
  new THREE.LineBasicMaterial({ color: 0x555555 }),
);
scene.add(boxLines);

function setBox(min, max) {
  boxMin = min;
  boxMax = max;
  const a = toThree(...min);
  const b = toThree(...max);
  boxLines.position.copy(a.clone().add(b).multiplyScalar(0.5));
  boxLines.scale.set(Math.abs(b.x - a.x), Math.abs(b.y - a.y), Math.abs(b.z - a.z));
  orbit.target.copy(boxLines.position);
}
setBox(boxMin, boxMax);

// The target (orange) and the tool from /state (green).
function sphere(radius, color) {
  const mesh = new THREE.Mesh(new THREE.SphereGeometry(radius, 24, 16), new THREE.MeshStandardMaterial({ color }));
  mesh.visible = false;
  scene.add(mesh);
  return mesh;
}
const targetMesh = sphere(2.5, 0xc8501a);
const toolMesh = sphere(2, 0x1f6f6b);

// Drive, Stop and the status text

const driveBox = document.getElementById("drive");
const info = document.getElementById("info");

driveBox.addEventListener("change", () => { driveStart = performance.now(); });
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
  send("/stop");
}

function animate(now) {
  // Before Drive is ticked, show where the motion will start.
  const t = driveBox.checked ? (now - driveStart) / 1000 : 0;
  const target = nextTarget(t);

  if (target && driveBox.checked && connected && now - lastSent >= SEND_EVERY_MS) {
    lastSent = now;
    const args = [target.x, target.y, target.z];
    if (target.yaw !== undefined) args.push(target.yaw, target.tiltX ?? 0, target.tiltY ?? 0);
    send("/target", args);
  }

  targetMesh.visible = Boolean(target);
  if (target) targetMesh.position.copy(toThree(target.x, target.y, target.z));

  showInfo(target);
  orbit.update();
  renderer.render(scene, camera);
  labels.render(scene, camera);
}
renderer.setAnimationLoop(animate);

function showInfo(target) {
  const f = (n) => n.toFixed(1);
  const lines = [connected ? "Connected to the bridge" : "Not connected. Is UR Robot Bridge open?"];
  if (robot) lines.push(`Mode: ${robot.mode}${robot.busy ? " (busy)" : ""}   Tool at ${f(robot.x)}, ${f(robot.y)}, ${f(robot.z)} cm`);
  if (target) lines.push(`Target at ${f(target.x)}, ${f(target.y)}, ${f(target.z)} cm`);
  lines.push(driveBox.checked ? "Driving. Space or Stop to stop." : "Tick Drive to send targets.");
  lines.push(status);
  info.textContent = lines.join("\n");
}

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
      const [x, y, z, mode, busy, yaw, tiltX, tiltY] = args;
      robot = { x, y, z, mode, busy: busy === 1, yaw, tiltX, tiltY };
      toolMesh.position.copy(toThree(x, y, z));
      toolMesh.visible = true;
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

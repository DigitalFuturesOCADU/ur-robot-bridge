// UR Robot Bridge starter for p5.js 2.x.
//
// Change nextTarget() to make your own motion. Everything else connects to the
// bridge, shows what the robot is doing, and gives you a Stop button.
//
// Positions are in centimetres in the robot's base frame. The canvas shows the
// working area from above: screen right is +x, screen up is +y.

const BRIDGE_URL = "ws://localhost:8765/ws";
const SEND_EVERY_MS = 33;   // about 30 targets a second

// The working area in cm. The bridge sends the real one when the sketch connects.
let boxMin = [-40, -90, 15];
let boxMax = [40, -40, 65];

let socket;
let connected = false;
let driving;              // the Drive checkbox: targets are sent only while it is ticked
let robot = null;         // latest /state: { x, y, z, mode, busy, yaw, tiltX, tiltY }
let status = "";          // latest /status text
let lastSent = 0;

function setup() {
  createCanvas(600, 400).parent(select("main"));
  const row = createDiv().parent(select("main"));
  driving = createCheckbox(" Drive", false).parent(row);
  createButton("Stop").parent(row).mousePressed(stopArm);
  // Resume clears only a stop this sketch made. A stop pressed in the bridge's
  // window, or one from the robot, is cleared in the window.
  createButton("Resume").parent(row).mousePressed(() => send("/resume"));
  connect();
}

// Your motion goes here. Return a point in cm, { x, y, z }, optionally with
// yaw, tiltX and tiltY in degrees. Return null to send nothing, and the arm
// pauses a quarter of a second later.
//
// This one follows the mouse over the canvas at the middle height.
function nextTarget() {
  if (mouseX < 0 || mouseX > width || mouseY < 0 || mouseY > height) return null;
  return {
    x: map(mouseX, 0, width, boxMin[0], boxMax[0]),
    y: map(mouseY, height, 0, boxMin[1], boxMax[1]),
    z: (boxMin[2] + boxMax[2]) / 2,
  };
}

function draw() {
  background(250);

  const target = driving.checked() ? nextTarget() : null;
  if (target && connected && millis() - lastSent >= SEND_EVERY_MS) {
    lastSent = millis();
    const args = [target.x, target.y, target.z];
    if (target.yaw !== undefined) args.push(target.yaw, target.tiltX ?? 0, target.tiltY ?? 0);
    send("/target", args);
  }

  if (target) drawPoint(target, color(200, 80, 26), false);
  if (robot) drawPoint(robot, color(31, 111, 107), true);
  drawText();
}

function keyPressed() {
  if (key === " ") stopArm();
  if (key === "r" || key === "R") send("/resume");
}

function stopArm() {
  driving.checked(false);
  send("/stop");
}

// Drawing

function toScreen(p) {
  return [map(p.x, boxMin[0], boxMax[0], 0, width), map(p.y, boxMin[1], boxMax[1], height, 0)];
}

function drawPoint(p, c, filled) {
  const [sx, sy] = toScreen(p);
  const size = map(p.z, boxMin[2], boxMax[2], 12, 40);   // bigger when higher
  if (filled) { noStroke(); fill(c); } else { noFill(); stroke(c); strokeWeight(2); }
  circle(sx, sy, size);
}

function drawText() {
  noStroke();
  fill(30);
  textSize(13);
  text(connected ? "Connected to the bridge" : "Not connected. Is UR Robot Bridge open?", 10, 20);
  if (robot) {
    text(`Mode: ${robot.mode}${robot.busy ? " (busy)" : ""}   Tool at ${robot.x.toFixed(1)}, ${robot.y.toFixed(1)}, ${robot.z.toFixed(1)} cm`, 10, 38);
  }
  text(driving.checked() ? "Driving. Space or Stop to stop." : "Tick Drive to send targets.", 10, height - 30);
  text(status, 10, height - 12);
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
    } else if (address === "/status") {
      status = args[0];
    } else if (address === "/workspace") {
      boxMin = args.slice(0, 3);
      boxMax = args.slice(3, 6);
    }
  };
}

function send(address, args = []) {
  if (connected) socket.send(JSON.stringify({ address, args }));
}

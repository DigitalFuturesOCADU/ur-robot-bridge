// Send one point: a p5.js 2.x sender for ur-robot-bridge.
//
// Type a point, or click the canvas to pick x and y, then press Send. The
// sketch sends one /move message. The arm goes there in a straight line and
// stops, like a MoveL on the pendant. Nothing more needs to be sent.
//
// Points are in centimetres in the robot's base frame, the same axes and
// origin as the pendant's Base view. The pendant shows millimetres, so divide
// its numbers by 10. Yaw turns the tool from fingers down, in degrees.

const BRIDGE_URL = "ws://localhost:8765/ws";

// The workspace box in cm. The bridge sends the real box as /workspace when
// the sketch connects, and the sketch uses that.
let BOX_MIN = [-40, -90, 15];
let BOX_MAX = [40, -40, 65];

let socket;
let connected = false;
let inputs = {};      // x, y, z, yaw number fields
let speedSlider;
let robot = null;     // latest /state in cm: { x, y, z, mode }
let sent = null;      // the last point sent, to draw it
let replies = [];     // the last few /status texts, newest first

function setup() {
  const canvas = createCanvas(600, 400);
  canvas.parent(select("main"));

  const row = createDiv().parent(select("main"));
  for (const [name, value] of [["x", 0], ["y", -65], ["z", 40], ["yaw", 0]]) {
    createSpan(` ${name} `).parent(row);
    inputs[name] = createInput(String(value), "number").parent(row);
  }
  createSpan("  speed ").parent(row);
  speedSlider = createSlider(0.1, 1, 0.2, 0.1).parent(row);
  createButton("Send /move").parent(row).mousePressed(sendPoint);
  createButton("Stop").parent(row).mousePressed(() => send("/stop"));

  connect();
}

function sendPoint() {
  const point = ["x", "y", "z", "yaw"].map((k) => Number(inputs[k].value()));
  // x y z, yaw, speed: five numbers. The Messages page of the bridge's website lists the others.
  send("/move", [...point, speedSlider.value()]);
  sent = point;
}

// Clicking the canvas fills in x and y. It does not send.
function mousePressed() {
  if (mouseX < 0 || mouseX > width || mouseY < 0 || mouseY > height) return;
  inputs.x.value(map(mouseX, 0, width, BOX_MIN[0], BOX_MAX[0]).toFixed(1));
  inputs.y.value(map(mouseY, height, 0, BOX_MIN[1], BOX_MAX[1]).toFixed(1));
}

function draw() {
  background(250);
  drawGrid();

  // The canvas is the box seen from above. Screen right is +x, screen up is +y.
  const toScreen = (x, y) => [map(x, BOX_MIN[0], BOX_MAX[0], 0, width), map(y, BOX_MIN[1], BOX_MAX[1], height, 0)];

  if (sent) {
    const [sx, sy] = toScreen(sent[0], sent[1]);
    noFill();
    stroke(200, 80, 26);
    circle(sx, sy, 24);
    if (robot) line(...toScreen(robot.x, robot.y), sx, sy);
  }
  if (robot) {
    noStroke();
    fill(31, 111, 107);
    circle(...toScreen(robot.x, robot.y), map(robot.z, BOX_MIN[2], BOX_MAX[2], 12, 42));   // bigger when higher
  }

  noStroke();
  fill(30);
  textSize(13);
  text(connected ? "Connected to the bridge" : "Not connected. Is the bridge running?", 10, 20);
  if (robot) {
    text(`Mode: ${robot.mode}   Tool at ${robot.x.toFixed(1)}, ${robot.y.toFixed(1)}, ${robot.z.toFixed(1)} cm`, 10, 38);
  }
  text(`Box: x ${BOX_MIN[0]} to ${BOX_MAX[0]}, y ${BOX_MIN[1]} to ${BOX_MAX[1]}, z ${BOX_MIN[2]} to ${BOX_MAX[2]} cm`, 10, 56);
  replies.forEach((r, i) => {
    fill(30, 30, 30, 255 - i * 45);
    text(r, 10, height - 12 - i * 18);
  });
}

function drawGrid() {
  stroke(225);
  for (let i = 1; i < 10; i++) {
    line((i * width) / 10, 0, (i * width) / 10, height);
    line(0, (i * height) / 10, width, (i * height) / 10);
  }
}

// WebSocket

function connect() {
  socket = new WebSocket(BRIDGE_URL);
  socket.onopen = () => (connected = true);
  socket.onclose = () => {
    connected = false;
    setTimeout(connect, 1000);   // try again every second
  };
  socket.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.address === "/state") {
      const [x, y, z, mode] = msg.args;
      robot = { x, y, z, mode };
    } else if (msg.address === "/workspace") {
      BOX_MIN = msg.args.slice(0, 3);
      BOX_MAX = msg.args.slice(3, 6);
    } else if (msg.address === "/status") {
      // Moving to ..., Arrived at ..., Cannot move: ... and so on.
      replies = [msg.args[0], ...replies].slice(0, 5);
    }
  };
}

function send(address, args = []) {
  if (connected) {
    socket.send(JSON.stringify({ address, args }));
  }
}

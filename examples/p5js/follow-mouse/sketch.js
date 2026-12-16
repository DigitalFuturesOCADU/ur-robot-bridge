// Follow the mouse: a p5.js 2.x sender for ur-robot-bridge.
//
// The canvas is the workspace box seen from above. While the mouse is over
// the canvas, the sketch sends its position as a /target every frame. The
// slider sets the height. Move the mouse off the canvas and the targets stop,
// so the bridge's watchdog pauses the arm. Space sends /stop, R sends /resume.
// /resume only clears a stop this sketch made with /stop. A stop pressed in the
// bridge's window, or one from the robot, is cleared in the window.
//
// Targets are in centimetres in the robot's base frame, the same axes and
// origin as the pendant's Base view. The pendant shows millimetres, so divide
// its numbers by 10. The bridge clamps targets to the box and limits speed. The
// dot shows where the robot's tool actually is, from the /state messages the
// bridge sends back.

const BRIDGE_URL = "ws://localhost:8765/ws";

// The workspace box in cm. These are starting values. The bridge sends the
// real box as /workspace when the sketch connects, and the sketch uses that.
let BOX_MIN = [-40, -90, 15];
let BOX_MAX = [40, -40, 65];

let socket;
let connected = false;
let heightSlider;
let robot = null;     // latest /state in cm: { x, y, z, mode, busy }
let status = "Connecting...";

function setup() {
  const canvas = createCanvas(600, 400);
  canvas.parent(select("main"));

  const row = createDiv().parent(select("main"));
  createSpan("Height (cm) ").parent(row);
  heightSlider = createSlider(BOX_MIN[2], BOX_MAX[2], (BOX_MIN[2] + BOX_MAX[2]) / 2, 0.5).parent(row);
  createButton("Stop").parent(row).mousePressed(() => send("/stop"));
  createButton("Resume").parent(row).mousePressed(() => send("/resume"));

  connect();
}

function draw() {
  background(250);
  drawGrid();

  const over = mouseX >= 0 && mouseX <= width && mouseY >= 0 && mouseY <= height;
  if (over) {
    // Screen right is +x. Screen up is +y in the robot base frame.
    const x = map(mouseX, 0, width, BOX_MIN[0], BOX_MAX[0]);
    const y = map(mouseY, height, 0, BOX_MIN[1], BOX_MAX[1]);
    send("/target", [x, y, heightSlider.value()]);
    noFill();
    stroke(200, 80, 26);
    circle(mouseX, mouseY, 24);
  }

  if (robot) {
    noStroke();
    fill(31, 111, 107);
    const size = map(robot.z, BOX_MIN[2], BOX_MAX[2], 12, 42);   // bigger when higher
    circle(map(robot.x, BOX_MIN[0], BOX_MAX[0], 0, width), map(robot.y, BOX_MIN[1], BOX_MAX[1], height, 0), size);
  }

  noStroke();
  fill(30);
  textSize(13);
  text(connected ? "Connected to the bridge" : "Not connected. Is the bridge running?", 10, 20);
  if (robot) {
    text(`Mode: ${robot.mode}${robot.busy ? " (busy)" : ""}   Tool at ${robot.x.toFixed(1)}, ${robot.y.toFixed(1)}, ${robot.z.toFixed(1)} cm`, 10, 38);
  }
  text(status, 10, height - 12);
}

function keyPressed() {
  if (key === " ") send("/stop");
  if (key === "r" || key === "R") send("/resume");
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
  socket.onopen = () => {
    connected = true;
    status = "Move the mouse over the canvas";
  };
  socket.onclose = () => {
    connected = false;
    setTimeout(connect, 1000);   // try again every second
  };
  socket.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.address === "/state") {
      const [x, y, z, mode, busy] = msg.args;
      robot = { x, y, z, mode, busy: busy === 1 };
    } else if (msg.address === "/workspace") {
      BOX_MIN = msg.args.slice(0, 3);
      BOX_MAX = msg.args.slice(3, 6);
      heightSlider.elt.min = BOX_MIN[2];
      heightSlider.elt.max = BOX_MAX[2];
    } else if (msg.address === "/status") {
      status = msg.args[0];
    }
  };
}

function send(address, args = []) {
  if (connected) {
    socket.send(JSON.stringify({ address, args }));
  }
}

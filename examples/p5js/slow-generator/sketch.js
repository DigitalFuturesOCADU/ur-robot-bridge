// Slow generator: a p5.js 2.x sender for ur-robot-bridge.
//
// Every two seconds the sketch picks the next point on a ring and sends it as
// one /move. The arm goes there in a straight line and holds until the next
// point. This is the shape of any program that makes points over time: work
// out a point, send it, wait, repeat.
//
// A new /move replaces the one under way. If a move takes longer than the
// time between points, the arm turns toward the new point before arriving.
//
// Points are in centimetres in the robot's base frame, the same axes and
// origin as the pendant's Base view.

const BRIDGE_URL = "ws://localhost:8765/ws";
const EVERY_MS = 2000;   // time between points
const SPEED = 0.4;       // share of the 25 cm/s cap: 10 cm/s
const POINTS = 8;        // points around the ring
const RADIUS = 15;       // cm

let BOX_MIN = [-40, -90, 15];
let BOX_MAX = [40, -40, 65];

let socket;
let connected = false;
let running = false;
let startButton;
let step = 0;
let lastSent = -Infinity;
let robot = null;
let trail = [];          // where the tool has been, in cm
let status = "Press Start";

function setup() {
  const canvas = createCanvas(600, 400);
  canvas.parent(select("main"));
  const row = createDiv().parent(select("main"));
  startButton = createButton("Start").parent(row).mousePressed(toggle);
  createButton("Stop the arm").parent(row).mousePressed(() => {
    running = false;
    startButton.html("Start");
    send("/stop");
  });
  connect();
}

function toggle() {
  running = !running;
  startButton.html(running ? "Pause" : "Start");
  // Clear a stop this sketch made with /stop. A stop made at the window or
  // by the robot stays, and the reply says to resume at the window.
  if (running) send("/resume");
  lastSent = -Infinity;   // send a point straight away
}

// The next point: around a ring in the middle of the box, rising and falling.
function pointAt(i) {
  const cx = (BOX_MIN[0] + BOX_MAX[0]) / 2;
  const cy = (BOX_MIN[1] + BOX_MAX[1]) / 2;
  const cz = (BOX_MIN[2] + BOX_MAX[2]) / 2;
  const a = (TWO_PI * i) / POINTS;
  return [cx + RADIUS * cos(a), cy + RADIUS * sin(a), cz + 5 * sin(2 * a)];
}

function draw() {
  if (running && connected && millis() - lastSent >= EVERY_MS) {
    const [x, y, z] = pointAt(step);
    send("/move", [x, y, z, 0, SPEED]);   // x y z, yaw, speed
    step = (step + 1) % POINTS;
    lastSent = millis();
  }

  background(250);
  const toScreen = (x, y) => [map(x, BOX_MIN[0], BOX_MAX[0], 0, width), map(y, BOX_MIN[1], BOX_MAX[1], height, 0)];

  // The ring of points, with the one sent last in orange.
  for (let i = 0; i < POINTS; i++) {
    const [x, y] = pointAt(i);
    const current = running && i === (step + POINTS - 1) % POINTS;
    noStroke();
    fill(current ? color(200, 80, 26) : 200);
    circle(...toScreen(x, y), current ? 14 : 8);
  }

  // Where the tool has been.
  noFill();
  stroke(31, 111, 107, 120);
  beginShape();
  for (const [x, y] of trail) vertex(...toScreen(x, y));
  endShape();
  if (robot) {
    noStroke();
    fill(31, 111, 107);
    circle(...toScreen(robot.x, robot.y), 16);
  }

  noStroke();
  fill(30);
  textSize(13);
  text(connected ? "Connected to the bridge" : "Not connected. Is the bridge running?", 10, 20);
  if (robot) text(`Mode: ${robot.mode}   Tool at ${robot.x.toFixed(1)}, ${robot.y.toFixed(1)}, ${robot.z.toFixed(1)} cm`, 10, 38);
  text(status, 10, height - 12);
}

// WebSocket

function connect() {
  socket = new WebSocket(BRIDGE_URL);
  socket.onopen = () => (connected = true);
  socket.onclose = () => {
    connected = false;
    setTimeout(connect, 1000);
  };
  socket.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.address === "/state") {
      const [x, y, z, mode] = msg.args;
      robot = { x, y, z, mode };
      trail.push([x, y]);
      if (trail.length > 300) trail.shift();
    } else if (msg.address === "/workspace") {
      BOX_MIN = msg.args.slice(0, 3);
      BOX_MAX = msg.args.slice(3, 6);
    } else if (msg.address === "/status") {
      status = msg.args[0];
      // A stop from the window or the robot ends the run here too.
      if (status.startsWith("Stopped")) {
        running = false;
        startButton.html("Start");
      }
    }
  };
}

function send(address, args = []) {
  if (connected) socket.send(JSON.stringify({ address, args }));
}

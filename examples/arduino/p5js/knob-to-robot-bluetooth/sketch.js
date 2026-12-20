// Knob to robot, over Bluetooth
// Hold the button on the Arduino and turn the knob: the robot's tool slides
// from side to side. Let go of the button and the robot pauses.
//
// Works with the knob_bluetooth Arduino sketch. Use Chrome or Edge, on the
// laptop that runs UR Robot Bridge: the bridge only listens to that laptop.
// Open UR Robot Bridge first. On a laptop without an arm it runs the fake robot.
//
// The button is a convenience, not a safety device.

// ---- The Arduino ----
// your board number: the same three digits as BOARD_NUMBER in the Arduino sketch
const BOARD_NUMBER = '900';
const SERVICE_UUID = '19b10000-e8f2-537e-4f6c-d104768a1' + BOARD_NUMBER;
const LINE_UUID = '19b10005-e8f2-537e-4f6c-d104768a1' + BOARD_NUMBER;

let status = 'not connected';
let knob = 0;            // 0 to 1023, from the Arduino
let smoothKnob = 0;
let buttonHeld = false;
let lastHeard = -1000;   // when the last line came in, in milliseconds

// ---- The robot ----
const BRIDGE_URL = 'ws://localhost:8765/ws';
let socket;
let bridgeConnected = false;
let robot = null;        // where the tool is, from the bridge: x, y, z, mode
let target = null;       // the point we are sending, or null when we send nothing
let maxStep = 0.2;       // cm the target may move each frame. 0.2 is about 12 cm a second

// the working area in cm. The bridge sends the real one when we connect.
let boxMin = [-40, -90, 15];
let boxMax = [40, -40, 65];

function setup() {
  createCanvas(600, 400);

  // one value comes from the board: a line of text. notify means it is sent to us
  bleSetup({
    serviceUUID: SERVICE_UUID,
    characteristics: [
      { name: 'line', uuid: LINE_UUID, type: 'string', notify: true, read: true }
    ]
  });

  let connectButton = createButton('Connect Arduino');
  connectButton.mousePressed(connectArduino);

  let stopButton = createButton('Stop');
  stopButton.mousePressed(stopRobot);
  let resumeButton = createButton('Resume');
  resumeButton.mousePressed(resumeRobot);

  connectBridge();
}

function draw() {
  moveRobot();
  drawView();
}

// ---- Talking to the Arduino ----

function connectArduino() {
  // Web Bluetooth only exists in Chrome and Edge
  if (!('bluetooth' in navigator)) {
    status = 'this browser cannot use Bluetooth. Open the page in Chrome or Edge';
    return;
  }
  bleConnect(); // opens a list of boards: pick Board- and your number
}

// p5-phone calls this every time a line comes in, 20 times a second.
// Each line looks like "512,1": the knob, then the button
function bleReceive(name, value) {
  let parts = value.split(',');
  if (name === 'line' && parts.length === 2) {
    knob = Number(parts[0]);
    buttonHeld = (parts[1] === '1');
    lastHeard = millis();
  }
}

// false when nothing has come in for a moment, for example if the board is off
function arduinoIsThere() {
  return millis() - lastHeard < 500;
}

// ---- Driving the robot ----

function moveRobot() {
  // the knob is a little noisy, so ease toward it
  smoothKnob = lerp(smoothKnob, knob, 0.1);

  // send only when everything is there and the button is held.
  // When we send nothing, the bridge pauses the arm.
  let ready = bridgeConnected && robot !== null && robot.mode !== 'stopped';
  if (!ready || !arduinoIsThere() || !buttonHeld) {
    target = null;
    return;
  }

  // begin from where the tool is now, so it never jumps
  if (target === null) {
    target = createVector(robot.x, robot.y, robot.z);
  }

  // the knob slides the tool along x, through the middle of the working area
  let goal = createVector(
    map(smoothKnob, 0, 1023, boxMin[0], boxMax[0]),
    (boxMin[1] + boxMax[1]) / 2,
    (boxMin[2] + boxMax[2]) / 2
  );

  // move the target toward the goal by one small step
  let step = p5.Vector.sub(goal, target);
  step.limit(maxStep);
  target.add(step);

  sendToBridge('/target', [target.x, target.y, target.z]);
}

// ---- Talking to the bridge ----

function connectBridge() {
  socket = new WebSocket(BRIDGE_URL);

  socket.onopen = function () {
    bridgeConnected = true;
  };

  socket.onclose = function () {
    bridgeConnected = false;
    robot = null;
    setTimeout(connectBridge, 1000); // try again every second
  };

  socket.onmessage = function (event) {
    let message = JSON.parse(event.data);
    if (message.address === '/state') {
      robot = {
        x: message.args[0],
        y: message.args[1],
        z: message.args[2],
        mode: message.args[3]
      };
    } else if (message.address === '/workspace') {
      boxMin = message.args.slice(0, 3);
      boxMax = message.args.slice(3, 6);
    }
  };
}

function sendToBridge(address, args) {
  if (bridgeConnected) {
    socket.send(JSON.stringify({ address: address, args: args }));
  }
}

function stopRobot() {
  sendToBridge('/stop', []);
}

function resumeRobot() {
  sendToBridge('/resume', []);
}

// ---- Drawing ----

// the canvas is the working area seen from the front: x across, z up
function drawView() {
  background(250);

  // the line the knob moves along
  let lineY = screenY((boxMin[2] + boxMax[2]) / 2);
  stroke(210);
  strokeWeight(1);
  line(0, lineY, width, lineY);

  // the knob
  stroke(200, 80, 26);
  strokeWeight(2);
  if (buttonHeld) {
    fill(200, 80, 26);
  } else {
    noFill();
  }
  circle(map(smoothKnob, 0, 1023, 0, width), lineY, 24);

  // the tool
  if (robot !== null) {
    noStroke();
    fill(31, 111, 107);
    circle(screenX(robot.x), screenY(robot.z), 14);
  }

  noStroke();
  fill(30);
  textSize(13);
  text(arduinoStatus(), 10, 20);
  if (robot !== null) {
    let place = nf(robot.x, 1, 1) + ', ' + nf(robot.y, 1, 1) + ', ' + nf(robot.z, 1, 1);
    text('Bridge: ' + robot.mode + '. Tool at ' + place + ' cm', 10, 38);
  } else {
    text('Bridge: not connected. Is UR Robot Bridge open?', 10, 38);
  }
}

function arduinoStatus() {
  if (!arduinoIsThere()) {
    return 'Arduino: ' + status;
  }
  if (buttonHeld) {
    return 'Arduino: knob ' + round(knob) + ', button held';
  }
  return 'Arduino: knob ' + round(knob) + '. Hold the button to move the robot';
}

function screenX(x) {
  return map(x, boxMin[0], boxMax[0], 0, width);
}

function screenY(z) {
  return map(z, boxMin[2], boxMax[2], height, 0);
}

function keyPressed() {
  if (key === ' ') {
    stopRobot();
  }
}

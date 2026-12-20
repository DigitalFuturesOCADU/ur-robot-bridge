// Robot to light, over USB
// The higher the robot's tool is, the brighter the LED on the Arduino.
// This sketch only listens to the robot. Move the arm from the bridge's window,
// with a clip, or with another example, and watch the light follow.
//
// Works with the light_usb Arduino sketch. Use Chrome or Edge.
// Open UR Robot Bridge first. On a laptop without an arm it runs the fake robot.

// ---- The Arduino ----
let port;                // the USB connection
let status = 'not connected';
let brightness = 0;      // 0 to 255
let lastSent = -1;       // the last number we sent
let lastSendTime = 0;
let sendEvery = 50;      // send at most every 50 ms

// ---- The robot ----
const BRIDGE_URL = 'ws://localhost:8765/ws';
let robot = null;        // the latest from the bridge: x, y, z, mode
let gripper = null;      // the latest from the gripper: amount, holding

// the working area in cm. The bridge sends the real one when we connect.
let boxMin = [-40, -90, 15];
let boxMax = [40, -40, 65];

function setup() {
  createCanvas(600, 400);

  let connectButton = createButton('Connect Arduino');
  connectButton.mousePressed(connectArduino);

  connectBridge();
}

function draw() {
  chooseBrightness();
  sendToArduino();
  drawView();
}

// Your response goes here. Turn something the robot is doing into a number
// from 0 to 255. You could use robot.x, robot.mode, or gripper.holding.
function chooseBrightness() {
  if (robot === null) {
    brightness = 0;
    return;
  }
  brightness = map(robot.z, boxMin[2], boxMax[2], 0, 255, true);
  brightness = round(brightness);
}

// ---- Talking to the Arduino ----

function connectArduino() {
  // Web Serial only exists in Chrome and Edge
  if (!('serial' in navigator)) {
    status = 'this browser cannot use USB. Open the page in Chrome or Edge';
    return;
  }
  if (!port) {
    port = createSerial();
  }
  if (!port.opened()) {
    port.open(115200); // opens a list of ports: pick the Arduino
  }
}

// send the number as one line, only when it changes
function sendToArduino() {
  if (!port) {
    return;
  }
  if (!port.opened()) {
    status = 'not connected';
    lastSent = -1;
    return;
  }
  if (brightness !== lastSent && millis() - lastSendTime >= sendEvery) {
    port.print(brightness + '\n');
    lastSent = brightness;
    lastSendTime = millis();
    status = 'sent ' + brightness;
  }
}

// ---- Listening to the bridge ----

function connectBridge() {
  let socket = new WebSocket(BRIDGE_URL);

  socket.onclose = function () {
    robot = null;
    gripper = null;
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
    } else if (message.address === '/gripper/state') {
      gripper = {
        amount: message.args[0],             // 0 open, 1 closed
        holding: (message.args[1] === 1)
      };
    } else if (message.address === '/workspace') {
      boxMin = message.args.slice(0, 3);
      boxMax = message.args.slice(3, 6);
    }
  };
}

// ---- Drawing ----

// the canvas is the working area seen from the front: x across, z up
function drawView() {
  background(250);

  if (robot !== null) {
    let x = map(robot.x, boxMin[0], boxMax[0], 0, width);
    let y = map(robot.z, boxMin[2], boxMax[2], height, 0);

    // the glow is as strong as the light
    noStroke();
    fill(255, 170, 40, brightness);
    circle(x, y, 120);
    fill(31, 111, 107);
    circle(x, y, 14);
  }

  noStroke();
  fill(30);
  textSize(13);
  text('Arduino: ' + status, 10, 20);
  if (robot !== null) {
    text('Bridge: ' + robot.mode + '. Tool height ' + nf(robot.z, 1, 1) + ' cm', 10, 38);
  } else {
    text('Bridge: not connected. Is UR Robot Bridge open?', 10, 38);
  }
}

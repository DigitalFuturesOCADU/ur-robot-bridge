// Knob to robot, over USB, in three.js
// Hold the button on the Arduino and turn the knob: the robot's tool moves
// around the orange circle. Let go of the button and the robot pauses.
//
// Works with the knob_usb Arduino sketch. Use Chrome or Edge.
// Open UR Robot Bridge first. On a laptop without an arm it runs the fake robot.
//
// The button is a convenience, not a safety device.

import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

// ---- The Arduino ----
let arduinoStatus = 'not connected';
let knob = 0;             // 0 to 1023, from the Arduino
let smoothKnob = 0;
let buttonHeld = false;
let lastHeard = -1000;    // when the last line came in, in milliseconds

// ---- The robot ----
const BRIDGE_URL = 'ws://localhost:8765/ws';
let socket;
let bridgeConnected = false;
let robot = null;         // where the tool is, from the bridge: x, y, z, mode
let target = null;        // the point we are sending, or null when we send nothing
let angle = 0;            // where on the circle we are, in radians
let lastSend = 0;
const SEND_EVERY = 33;    // milliseconds, about 30 targets a second
const MAX_STEP = 0.4;     // cm the target may move each time. 0.4 is about 12 cm a second

// the working area in cm. The bridge sends the real one when we connect.
let boxMin = [-40, -90, 15];
let boxMax = [40, -40, 65];

// three.js has y up and the robot has z up. One three.js unit is 1 cm.
// These two functions are the only place that converts.
function toThree(x, y, z) {
  return new THREE.Vector3(x, z, -y);
}
function toRobot(v) {
  return [v.x, -v.z, v.y];
}

// ---- The scene ----

const scene = new THREE.Scene();
scene.background = new THREE.Color(0xf3f4f1);
scene.add(new THREE.HemisphereLight(0xffffff, 0x999999, 3));
scene.add(new THREE.GridHelper(200, 20, 0xc8c8c4, 0xdcdcd8)); // 10 cm squares

const camera = new THREE.PerspectiveCamera(45, innerWidth / innerHeight, 1, 3000);
camera.position.set(90, 120, 200);

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(devicePixelRatio);
renderer.setSize(innerWidth, innerHeight);
document.body.appendChild(renderer.domElement);

const orbit = new OrbitControls(camera, renderer.domElement);

const boxLines = new THREE.LineSegments(
  new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)),
  new THREE.LineBasicMaterial({ color: 0x555555 })
);
scene.add(boxLines);

const circle = new THREE.Mesh(
  new THREE.TorusGeometry(1, 0.01, 8, 96),
  new THREE.MeshStandardMaterial({ color: 0xc8501a })
);
circle.rotation.x = Math.PI / 2; // lay it flat
scene.add(circle);

const knobBall = new THREE.Mesh(
  new THREE.SphereGeometry(2.5, 24, 16),
  new THREE.MeshStandardMaterial({ color: 0xc8501a })
);
scene.add(knobBall);

const toolBall = new THREE.Mesh(
  new THREE.SphereGeometry(2, 24, 16),
  new THREE.MeshStandardMaterial({ color: 0x1f6f6b })
);
toolBall.visible = false;
scene.add(toolBall);

// fit the box and the circle to the working area
let centre = new THREE.Vector3();
let radius = 10;

function setBox(min, max) {
  boxMin = min;
  boxMax = max;
  let a = toThree(min[0], min[1], min[2]);
  let b = toThree(max[0], max[1], max[2]);
  centre = a.clone().add(b).multiplyScalar(0.5);
  boxLines.position.copy(centre);
  boxLines.scale.set(Math.abs(b.x - a.x), Math.abs(b.y - a.y), Math.abs(b.z - a.z));

  // the circle fills about two thirds of the narrower side
  radius = Math.min(boxLines.scale.x, boxLines.scale.z) / 3;
  circle.position.copy(centre);
  circle.scale.set(radius, radius, radius);
  orbit.target.copy(centre);
}
setBox(boxMin, boxMax);

// a point on the circle, as a three.js position
function pointOnCircle(a) {
  return new THREE.Vector3(
    centre.x + Math.cos(a) * radius,
    centre.y,
    centre.z + Math.sin(a) * radius
  );
}

// ---- Every frame ----

function animate(now) {
  // the knob is a little noisy, so ease toward it.
  // All the way round is most of a full turn, so the two ends do not meet.
  smoothKnob += (knob - smoothKnob) * 0.1;
  let knobAngle = (smoothKnob / 1023) * Math.PI * 1.8;
  knobBall.position.copy(pointOnCircle(knobAngle));

  moveRobot(now, knobAngle);
  showInfo(now);

  orbit.update();
  renderer.render(scene, camera);
}
renderer.setAnimationLoop(animate);

function moveRobot(now, knobAngle) {
  // send only when everything is there and the button is held.
  // When we send nothing, the bridge pauses the arm.
  let ready = bridgeConnected && robot !== null && robot.mode !== 'stopped';
  if (!ready || !arduinoIsThere(now) || !buttonHeld) {
    target = null;
    return;
  }
  if (now - lastSend < SEND_EVERY) {
    return;
  }
  lastSend = now;

  // begin from where the tool is now, so it never jumps
  if (target === null) {
    target = toThree(robot.x, robot.y, robot.z);
    angle = knobAngle;
  }

  // go around the circle a little at a time, so a quick turn of the knob
  // follows the curve and does not cut across the middle
  let angleStep = MAX_STEP / radius;
  angle += THREE.MathUtils.clamp(knobAngle - angle, -angleStep, angleStep);

  // move the target toward that point by one small step
  let step = pointOnCircle(angle).sub(target);
  step.clampLength(0, MAX_STEP);
  target.add(step);

  sendToBridge('/target', toRobot(target));
}

function showInfo(now) {
  let lines = [];
  if (arduinoIsThere(now)) {
    if (buttonHeld) {
      lines.push('Arduino: knob ' + knob + ', button held');
    } else {
      lines.push('Arduino: knob ' + knob + '. Hold the button to move the robot');
    }
  } else {
    lines.push('Arduino: ' + arduinoStatus);
  }
  if (robot !== null) {
    let place = robot.x.toFixed(1) + ', ' + robot.y.toFixed(1) + ', ' + robot.z.toFixed(1);
    lines.push('Bridge: ' + robot.mode + '. Tool at ' + place + ' cm');
  } else {
    lines.push('Bridge: not connected. Is UR Robot Bridge open?');
  }
  document.getElementById('info').textContent = lines.join('\n');
}

// ---- Talking to the Arduino ----
// Web Serial is built into Chrome and Edge, so this needs no library.

async function connectArduino() {
  if (!('serial' in navigator)) {
    arduinoStatus = 'this browser cannot use USB. Open the page in Chrome or Edge';
    return;
  }
  try {
    let port = await navigator.serial.requestPort(); // opens a list of ports: pick the Arduino
    await port.open({ baudRate: 115200 });
    arduinoStatus = 'connected, waiting for the knob';

    // text arrives in pieces, so keep the unfinished line for next time
    let reader = port.readable.pipeThrough(new TextDecoderStream()).getReader();
    let unfinished = '';
    while (true) {
      let { value, done } = await reader.read();
      if (done) {
        break;
      }
      let lines = (unfinished + value).split('\n');
      unfinished = lines.pop();
      for (let line of lines) {
        readLine(line);
      }
    }
    arduinoStatus = 'not connected';
  } catch (error) {
    arduinoStatus = error.message; // no port picked, port in use, or cable pulled
  }
}

// each line looks like "512,1": the knob, then the button
function readLine(line) {
  let parts = line.trim().split(',');
  if (parts.length === 2) {
    knob = Number(parts[0]);
    buttonHeld = (parts[1] === '1');
    lastHeard = performance.now();
  }
}

// false when nothing has come in for a moment, for example if the cable is out
function arduinoIsThere(now) {
  return now - lastHeard < 300;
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
    toolBall.visible = false;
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
      toolBall.position.copy(toThree(robot.x, robot.y, robot.z));
      toolBall.visible = true;
    } else if (message.address === '/workspace') {
      setBox(message.args.slice(0, 3), message.args.slice(3, 6));
    }
  };
}
connectBridge();

function sendToBridge(address, args) {
  if (bridgeConnected) {
    socket.send(JSON.stringify({ address: address, args: args }));
  }
}

// ---- Buttons and keys ----

function stopRobot() {
  sendToBridge('/stop', []);
}

document.getElementById('connect').addEventListener('click', connectArduino);
document.getElementById('stop').addEventListener('click', stopRobot);
document.getElementById('resume').addEventListener('click', function () {
  sendToBridge('/resume', []);
});

addEventListener('keydown', function (event) {
  if (event.code === 'Space') {
    event.preventDefault(); // so space never presses a focused button
    stopRobot();
  }
});

addEventListener('resize', function () {
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight);
});

// The ready-made remote. The code in the bridge's window opens this page unless
// someone sets their own. To make your own, start from a phone starter instead.

const SPEED = 20;      // cm a second, how fast the point sent can move. The bridge has its own cap
const STRIP = 56;      // px, the height strip beside the pad
const GRIPPER = 64;    // px, the row of gripper buttons

let point = null;      // the target in cm, while a finger is down
let held = null;       // where the finger wants the tool, in cm

function setup() {
  createCanvas(windowWidth, windowHeight);
  textFont('system-ui');
  lockGestures();
  const found = robotSetup({ name: 'Phone' });
  document.getElementById('no-room').hidden = found;
  enableRobotTap('Tap to join');
  document.getElementById('open').addEventListener('click', () => robotGripper(0));
  document.getElementById('close').addEventListener('click', () => robotGripper(1));
}

// The space for the pad and the strip, above the gripper buttons.
function places() {
  const s = robotSpace(), a = robotArea;
  const w = s.w - STRIP - 16, h = s.h - GRIPPER;
  const scale = min(w / (a.x1 - a.x0), h / (a.y1 - a.y0));
  const pad = { w: scale * (a.x1 - a.x0), h: scale * (a.y1 - a.y0) };
  pad.x = s.x + (w - pad.w) / 2;
  pad.y = s.y + (h - pad.h) / 2;
  const tall = max(pad.h, min(h, 220));
  return { pad, strip: { x: s.x + s.w - STRIP, y: s.y + (h - tall) / 2, w: STRIP, h: tall } };
}

// The pad moves the tool sideways and near or far. The strip changes the height.
// Whichever the finger started on, the other stays as it was.
function wantedPoint(finger, { pad, strip }) {
  if (!held) held = { x: robotState.x, y: robotState.y, z: robotState.z };
  if (finger.startX >= strip.x - 8) {
    held.z = robotUp(1 - (finger.y - strip.y) / strip.h);
  } else {
    held.x = robotAcross((finger.x - pad.x) / pad.w);
    held.y = robotDeep((finger.y - pad.y) / pad.h);
  }
  return held;
}

function draw() {
  background(255);
  document.getElementById('fingers').hidden = !robotConnected;
  if (!robotConnected || !robotState) return;
  const at = places();
  if (robotFinger && robotMayDrive) {
    const wanted = wantedPoint(robotFinger, at);
    point = robotStep(point || robotState, wanted, SPEED * deltaTime / 1000);
    robotTarget(point.x, point.y, point.z);
  } else {
    point = held = null;
  }
  drawPad(at.pad);
  drawStrip(at.strip);
}

function drawPad(pad) {
  const a = robotArea;
  const px = (p) => map(p.x, a.x0, a.x1, pad.x, pad.x + pad.w);
  const py = (p) => map(p.y, a.y1, a.y0, pad.y, pad.y + pad.h);
  noFill(); stroke(0); strokeWeight(2);
  rect(pad.x, pad.y, pad.w, pad.h);
  if (held) circle(px(held), py(held), 56);
  fill(0);
  circle(px(robotState), py(robotState), 22);
  noStroke(); textSize(13); textAlign(LEFT, TOP);
  text('Robot side', pad.x, pad.y - 18);
}

function drawStrip(strip) {
  const a = robotArea, y = (z) => map(z, a.z1, a.z0, strip.y, strip.y + strip.h, true);
  noFill(); stroke(0); strokeWeight(2);
  rect(strip.x, strip.y, strip.w, strip.h);
  if (held) line(strip.x, y(held.z), strip.x + strip.w, y(held.z));
  fill(0);
  rect(strip.x, y(robotState.z) - 5, strip.w, 10);
  noStroke(); textSize(13); textAlign(CENTER, TOP);
  text('Height', strip.x + strip.w / 2, strip.y - 18);
}

function windowResized() {
  resizeCanvas(windowWidth, windowHeight);
}

// Many phones, one driver. Everyone else points at where they would go.
// p5.js 2.x and p5-phone, through UR Robot Bridge.
//
// The bridge decides who drives. Ask for a turn is the button phone-robot.js
// draws. What the others can do while they wait is up to you: here each one
// leaves a mark, and the driver sees them all.
//
// Positions are in centimetres in the robot's base frame. The pad on the screen
// is the working area from above, with the side nearest the robot at the top.

const SPEED = 20;      // cm a second, how fast the point you send can move. The bridge has its own cap

let point = null;      // the target in cm, while the driver's finger is down

function setup() {
  createCanvas(windowWidth, windowHeight);
  lockGestures();
  // sendInterval is in ms. Marks go out 5 times a second at most, and only when they change.
  const found = robotSetup({ sendInterval: 200 });
  const form = document.getElementById('join');
  form.hidden = !found;
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    form.hidden = true;
    document.activeElement.blur();   // puts the keyboard away
    robotJoin(document.getElementById('name').value.trim());
  });
}

// The driver's motion. It runs only while a finger is down. Return a point in
// cm, { x, y, z }, or null to send nothing, and the arm pauses.
function nextTarget(finger) {
  return { ...pointUnder(finger), z: robotUp(0.5) };
}

// What a finger does on everyone else's phone. `me` is this phone's own values,
// and every phone can read them in `guests`.
function whileWaiting(finger) {
  const p = pointUnder(finger);
  me.x = round(p.x, 1);
  me.y = round(p.y, 1);
}

function draw() {
  background(255);
  const finger = robotFinger;
  const wanted = finger && robotMayDrive ? nextTarget(finger) : null;
  if (!wanted) {
    point = null;
    if (finger && !robotMayDrive) whileWaiting(finger);
  } else {
    // Start where the tool is and glide, so the arm can keep up.
    point = robotStep(point || robotState || wanted, wanted, SPEED * deltaTime / 1000);
    robotTarget(point.x, point.y, point.z);
  }
  if (robotConnected) drawPad();
}

function pointUnder(finger) {
  const pad = robotPad();
  return { x: robotAcross((finger.x - pad.x) / pad.w), y: robotDeep((finger.y - pad.y) / pad.h) };
}

function drawPad() {
  const pad = robotPad();
  noFill();
  stroke(0);
  strokeWeight(2);
  rect(pad.x, pad.y, pad.w, pad.h);

  if (!robotDriving) drawMark(me);
  for (const g of guests) drawMark(g);

  if (point) {                     // where the driver is sending the tool
    const p = robotOnPad(point);
    noFill();
    stroke(0);
    circle(p.x, p.y, 56);
  }
  if (robotState) {                // where the tool is
    const p = robotOnPad(robotState);
    fill(0);
    circle(p.x, p.y, 22);
  }
  if (robotAsking.length) {
    noStroke();
    fill(0);
    textSize(15);
    textAlign(LEFT, TOP);
    text(`Next: ${robotAsking.join(', ')}`, pad.x + 8, pad.y + 8, pad.w - 16);
  }
}

// A cross with the person's name.
function drawMark(someone) {
  if (someone.x === undefined || someone.y === undefined) return;
  const p = robotOnPad(someone);
  stroke(0);
  strokeWeight(2);
  line(p.x - 8, p.y - 8, p.x + 8, p.y + 8);
  line(p.x - 8, p.y + 8, p.x + 8, p.y - 8);
  noStroke();
  fill(0);
  textSize(13);
  textAlign(CENTER, TOP);
  text(someone.name, p.x, p.y + 12);
}

function windowResized() {
  resizeCanvas(windowWidth, windowHeight);
}

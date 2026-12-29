// One phone drives the robot, through UR Robot Bridge. p5.js 2.x and p5-phone.
//
// Change nextTarget() to make your own motion. phone-robot.js does the rest: it
// joins the robot whose code was scanned, and draws the bar and the Stop button.
//
// Positions are in centimetres in the robot's base frame. The pad on the screen
// is the working area from above, with the side nearest the robot at the top.

const SPEED = 20;      // cm a second, how fast the point you send can move. The bridge has its own cap

let point = null;      // the target in cm, while a finger is down

function setup() {
  createCanvas(windowWidth, windowHeight);
  lockGestures();
  robotSetup({ name: 'Phone' });
  enableRobotTap('Tap to join');
}

// Your motion goes here. It runs only while a finger is down. Return a point in
// cm, { x, y, z }, or null to send nothing, and the arm pauses.
//
// This one follows the finger, at the middle height.
function nextTarget(finger) {
  const pad = robotPad();
  return {
    x: robotAcross((finger.x - pad.x) / pad.w),
    y: robotDeep((finger.y - pad.y) / pad.h),
    z: robotUp(0.5),
  };
}

function draw() {
  background(255);
  // Lifting the finger ends the stream, and the arm pauses. Keep it that way.
  const wanted = robotFinger && robotMayDrive ? nextTarget(robotFinger) : null;
  if (!wanted) {
    point = null;
  } else {
    // Start where the tool is and glide, so the arm can keep up.
    point = robotStep(point || robotState || wanted, wanted, SPEED * deltaTime / 1000);
    robotTarget(point.x, point.y, point.z);
  }
  if (robotConnected) drawPad();
}

function drawPad() {
  const pad = robotPad();
  noFill();
  stroke(0);
  strokeWeight(2);
  rect(pad.x, pad.y, pad.w, pad.h);
  if (point) {                     // where you are sending the tool
    const p = robotOnPad(point);
    circle(p.x, p.y, 56);
  }
  if (robotState) {                // where the tool is
    const p = robotOnPad(robotState);
    fill(0);
    circle(p.x, p.y, 22);
  }
}

function windowResized() {
  resizeCanvas(windowWidth, windowHeight);
}

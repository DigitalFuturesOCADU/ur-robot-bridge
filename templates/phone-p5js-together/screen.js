// The screen for a group: a laptop, on a projector if you have one. It reads
// what every phone wants, combines it, and is the one that drives the robot.
//
// Change combine() to decide how people share the arm.
//
// Positions are in centimetres in the robot's base frame. The pad on the screen
// is the working area from above, with the side nearest the robot at the top.

const SPEED = 15;      // cm a second, how fast the group's point can move. The bridge has its own cap

let point = null;      // the target in cm

function setup() {
  createCanvas(windowWidth, windowHeight);
  robotSetup({ name: 'Screen', role: 'screen' });
  enableRobotTap('Click to join');
}

// How the group shares the arm. `people` is everyone who is touching now, each
// with what their phone put in `me`. Return a point in cm, { x, y, z }, or null
// to pause.
//
// This one goes to the average of everyone's points.
function combine(people) {
  if (people.length === 0) return null;
  let x = 0, y = 0;
  for (const p of people) {
    x += p.x / people.length;
    y += p.y / people.length;
  }
  return { x, y, z: robotUp(0.5) };
}

function draw() {
  background(255);
  if (!robotConnected) return;
  // Only numbers count, so one phone's mistake does not move the arm.
  const people = guests.filter((g) => g.on === true && Number.isFinite(g.x) && Number.isFinite(g.y));
  const wanted = combine(people);
  if (!wanted) {
    point = null;                  // nobody is touching, so the arm pauses
  } else {
    // Someone joining or leaving moves the average at once. This turns that into a glide.
    point = robotStep(point || robotState || wanted, wanted, SPEED * deltaTime / 1000);
    robotTarget(point.x, point.y, point.z);
  }
  drawPad(people);
}

function drawPad(people) {
  const pad = robotPad();
  noFill();
  stroke(0);
  strokeWeight(2);
  rect(pad.x, pad.y, pad.w, pad.h);
  for (const g of people) {        // what each person wants
    const p = robotOnPad(g);
    strokeWeight(1);
    circle(p.x, p.y, 24);
  }
  if (point) {                     // where the group is sending the tool
    const p = robotOnPad(point);
    strokeWeight(3);
    circle(p.x, p.y, 56);
  }
  if (robotState) {                // where the tool is
    const p = robotOnPad(robotState);
    fill(0);
    circle(p.x, p.y, 22);
  }
  noStroke();
  fill(0);
  textSize(18);
  text(`${people.length} touching`, pad.x + 10, pad.y + 26);
}

function windowResized() {
  resizeCanvas(windowWidth, windowHeight);
}

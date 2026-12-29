// A phone in a group. It never drives. It sends its own values to the room, and
// screen.js combines everyone's and drives with the result.
//
// Positions are in centimetres in the robot's base frame. The pad on the screen
// is the working area from above, with the side nearest the robot at the top.

function setup() {
  createCanvas(windowWidth, windowHeight);
  lockGestures();
  robotSetup({
    name: 'Phone',
    drives: false,       // no turn button. The screen drives
    me: { on: false },   // this phone's values, which the screen reads
    sendInterval: 200,   // ms. 30 phones share the server's daily allowance, so 5 changes a second
    quiet: true,         // this phone does not need the others' values
  });
  enableRobotTap('Tap to join');

  // On a computer, offer the screen, in the same room.
  const link = document.getElementById('to-screen');
  link.href = 'screen.html' + location.search;
  link.hidden = !matchMedia('(pointer: fine)').matches;
}

// Your input goes here. Put what this phone wants in `me`. Change what is in it
// here, and what is done with it in combine() in screen.js.
function whatIWant(finger) {
  me.on = finger !== null;
  if (!finger) return;
  const pad = robotPad();
  me.x = round(robotAcross((finger.x - pad.x) / pad.w), 1);
  me.y = round(robotDeep((finger.y - pad.y) / pad.h), 1);
}

function draw() {
  background(255);
  if (!robotConnected) return;
  whatIWant(robotFinger);

  const pad = robotPad();
  noFill();
  stroke(0);
  strokeWeight(2);
  rect(pad.x, pad.y, pad.w, pad.h);
  if (me.on) {                     // where you want the tool
    const p = robotOnPad(me);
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

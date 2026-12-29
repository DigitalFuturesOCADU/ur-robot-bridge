// A phone in a group. It never drives. It sends its own value to the room, and
// screen.js combines everyone's and drives with the result.
//
// Each phone pulls one direction of the arm. The screen shares them out: the
// first to join has x, the second y, the third z, the fourth x again.
//
// Positions are in centimetres in the robot's base frame, with Z up.

import { marker, put, render } from "./scene.js";

const AXES = { x: "sideways", y: "near and far", z: "up and down" };

const toolMark = marker(2, 0x000000);
const wantMark = marker(3, 0x999999);

lockGestures();
robotSetup({
  name: "Phone",
  drives: false,               // no turn button. The screen drives
  me: { on: false, pull: 0 },  // this phone's values, which the screen reads
  sendInterval: 200,           // ms. 30 phones share the server's daily allowance, so 5 changes a second
  quiet: true,                 // this phone does not need the others' values
});
enableRobotTap("Tap to join");

// On a computer, offer the screen, in the same room.
const link = document.getElementById("to-screen");
link.href = "screen.html" + location.search;
link.hidden = !matchMedia("(pointer: fine)").matches;

const words = document.createElement("div");
words.style.cssText = "position: fixed; z-index: 1; left: 16px; top: 108px; font: 20px system-ui, sans-serif";
document.body.append(words);

// Your input goes here. Put what this phone wants in `me`. This one is how far
// the finger is up the screen, from 0 to 1.
function whatIWant(finger) {
  me.on = finger !== null;
  if (!finger) return;
  const s = robotSpace();
  me.pull = Math.round(100 * Math.min(1, Math.max(0, 1 - (finger.y - s.y) / s.h))) / 100;
}

function animate() {
  requestAnimationFrame(animate);
  if (robotConnected) whatIWant(robotFinger);
  const axis = robotConnected && shared.axes ? shared.axes[shareClientId] : null;   // set by the screen
  words.textContent = !robotConnected ? "" : axis ? `You move it ${AXES[axis]}` : "Waiting for the screen";

  put(toolMark, robotState);
  const mine = axis && me.on && robotState ? { ...robotState, [axis]: at(axis, me.pull) } : null;
  put(wantMark, mine);
  render();
}
requestAnimationFrame(animate);

function at(axis, u) {
  const a = robotArea;
  return a[axis + "0"] + u * (a[axis + "1"] - a[axis + "0"]);
}

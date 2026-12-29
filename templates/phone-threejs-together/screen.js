// The screen for a group: a laptop, on a projector if you have one. It reads
// what every phone wants, combines it, and is the one that drives the robot.
//
// Change combine() to decide how people share the arm.
//
// Positions are in centimetres in the robot's base frame, with Z up.

import { marker, put, render } from "./scene.js";

const SPEED = 15;      // cm a second, how fast the group's point can move. The bridge has its own cap

let point = null;      // the target in cm
let last = 0;

const targetMark = marker(3, 0x999999);
const toolMark = marker(2, 0x000000);

robotSetup({ name: "Screen", role: "screen" });
enableRobotTap("Click to join");

const words = document.createElement("div");
words.style.cssText = "position: fixed; z-index: 1; left: 16px; top: 108px; font: 20px/1.5 system-ui, sans-serif; white-space: pre";
document.body.append(words);

// Share out the directions, in the order people joined. A phone keeps its own
// when others leave. Phones read this in `shared.axes`.
const axes = {};
function shareOut(phones) {
  const here = new Set(phones.map((g) => g.id));
  let changed = false;
  for (const id of Object.keys(axes)) {
    if (!here.has(id)) { delete axes[id]; changed = true; }
  }
  for (const g of phones) {
    if (axes[g.id]) continue;
    const count = (axis) => Object.values(axes).filter((a) => a === axis).length;
    axes[g.id] = ["x", "y", "z"].reduce((best, axis) => (count(axis) < count(best) ? axis : best));
    changed = true;
  }
  if (changed || !shared.axes) shared.axes = { ...axes };
}

// How the group shares the arm. `people` is everyone who is touching now, each
// with their direction in `axis` and what their phone put in `me`. Return a
// point in cm, { x, y, z }, or null to pause.
//
// This one moves each direction to the average of the people who have it, and
// leaves a direction alone while nobody pulls it.
function combine(people) {
  if (people.length === 0 || !robotState) return null;
  const goal = point ? { ...point } : { x: robotState.x, y: robotState.y, z: robotState.z };
  const across = { x: [robotArea.x0, robotArea.x1], y: [robotArea.y0, robotArea.y1], z: [robotArea.z0, robotArea.z1] };
  for (const axis of ["x", "y", "z"]) {
    const pulls = people.filter((p) => p.axis === axis).map((p) => Math.min(1, Math.max(0, p.pull)));
    if (pulls.length === 0) continue;
    const mean = pulls.reduce((a, b) => a + b) / pulls.length;
    goal[axis] = across[axis][0] + mean * (across[axis][1] - across[axis][0]);
  }
  return goal;
}

function animate(now) {
  requestAnimationFrame(animate);
  const seconds = (now - last) / 1000;
  last = now;
  let phones = [], people = [];
  if (robotConnected) {
    phones = guests.filter((g) => g.role === "phone");
    shareOut(phones);
    // Only numbers count, so one phone's mistake does not move the arm.
    people = phones.filter((g) => g.on === true && Number.isFinite(g.pull)).map((g) => ({ ...g, axis: axes[g.id] }));
  }
  const wanted = robotConnected ? combine(people) : null;
  if (!wanted) {
    point = null;                  // nobody is touching, so the arm pauses
  } else {
    // Someone joining or leaving moves the average at once. This turns that into a glide.
    point = robotStep(point || robotState || wanted, wanted, SPEED * seconds);
    robotTarget(point.x, point.y, point.z);
  }
  put(targetMark, point);
  put(toolMark, robotState);
  words.textContent = robotConnected ? `${phones.length} here, ${people.length} touching` : "";
  render();
}
requestAnimationFrame(animate);

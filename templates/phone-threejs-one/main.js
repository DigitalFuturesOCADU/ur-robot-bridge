// One phone drives the robot, through UR Robot Bridge. three.js and three-phone.
//
// Change nextTarget() to make your own motion. phone-robot.js does the rest: it
// joins the robot whose code was scanned, and draws the bar and the Stop button.
// scene.js draws the working area.
//
// Positions are in centimetres in the robot's base frame, with Z up.

import * as THREE from "three";
import { camera, marker, put, render, toRobot } from "./scene.js";

const SPEED = 20;      // cm a second, how fast the point you send can move. The bridge has its own cap

let point = null;      // the target in cm, while a finger is down
let last = 0;

const targetMark = marker(3, 0x999999);
const toolMark = marker(2, 0x000000);

lockGestures();
robotSetup({ name: "Phone" });
enableRobotTap("Tap to join");

// Your motion goes here. It runs only while a finger is down. Return a point in
// cm, { x, y, z }, or null to send nothing, and the arm pauses.
//
// This one finds where the finger points on a level plane through the middle of
// the working area. Points outside the area stay at its edge.
const ray = new THREE.Raycaster();
const hit = new THREE.Vector3();
function nextTarget(finger) {
  const height = robotUp(0.5);
  const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -height);
  ray.setFromCamera(new THREE.Vector2((2 * finger.x) / innerWidth - 1, 1 - (2 * finger.y) / innerHeight), camera);
  if (!ray.ray.intersectPlane(plane, hit)) return null;
  const p = toRobot(hit), a = robotArea;
  return { x: THREE.MathUtils.clamp(p.x, a.x0, a.x1), y: THREE.MathUtils.clamp(p.y, a.y0, a.y1), z: height };
}

function animate(now) {
  requestAnimationFrame(animate);
  const seconds = (now - last) / 1000;
  last = now;
  // Lifting the finger ends the stream, and the arm pauses. Keep it that way.
  const wanted = robotFinger && robotMayDrive ? nextTarget(robotFinger) : null;
  if (!wanted) {
    point = null;
  } else {
    // Start where the tool is and glide, so the arm can keep up.
    point = robotStep(point || robotState || wanted, wanted, SPEED * seconds);
    robotTarget(point.x, point.y, point.z);
  }
  put(targetMark, point);
  put(toolMark, robotState);
  render();
}
requestAnimationFrame(animate);

// What both the phone and the screen draw: the working area, and round markers in it.
//
// Positions are centimetres in the robot's base frame, which has Z up. three.js
// has Y up. One three.js unit is 1 cm, and toThree() and toRobot() are the only
// places that convert.

import * as THREE from "three";

export const toThree = (p) => new THREE.Vector3(p.x, p.z, -p.y);
export const toRobot = (v) => ({ x: v.x, y: -v.z, z: v.y });

export const scene = new THREE.Scene();
scene.background = new THREE.Color(0xffffff);
scene.add(new THREE.HemisphereLight(0xffffff, 0x999999, 3));

export const camera = new THREE.PerspectiveCamera(45, 1, 1, 3000);
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
document.body.append(renderer.domElement);

const box = new THREE.LineSegments(
  new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)),
  new THREE.LineBasicMaterial({ color: 0x000000 }),
);
box.visible = false;
scene.add(box);

// A ball, with a line down to the bottom of the working area to show where it is.
export function marker(radius, color) {
  const group = new THREE.Group();
  const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(0, -1, 0)]), new THREE.LineBasicMaterial({ color }));
  group.add(new THREE.Mesh(new THREE.SphereGeometry(radius, 24, 16), new THREE.MeshStandardMaterial({ color, transparent: true, opacity: 0.8 })), line);
  group.userData.line = line;
  group.visible = false;
  scene.add(group);
  return group;
}

// Show a marker at a point in cm, or hide it for null.
export function put(group, p) {
  group.visible = Boolean(p && robotArea);
  if (!group.visible) return;
  group.position.copy(toThree(p));
  group.userData.line.scale.y = Math.max(0.01, p.z - robotArea.z0);
}

// Draw the working area, from in front and above. Right is +x, and the far side is the robot's.
export function render() {
  const a = robotArea;
  box.visible = Boolean(a);
  if (a) {
    const low = toThree({ x: a.x0, y: a.y0, z: a.z0 }), high = toThree({ x: a.x1, y: a.y1, z: a.z1 });
    box.position.copy(low).add(high).multiplyScalar(0.5);
    box.scale.set(Math.abs(high.x - low.x), Math.abs(high.y - low.y), Math.abs(high.z - low.z));
    // Far enough for the box to fit between the bar and the buttons.
    const s = robotSpace(), aspect = innerWidth / innerHeight;
    const tan = Math.tan((camera.fov * Math.PI) / 360);
    const far = Math.max(box.scale.x / (2 * tan * aspect * (s.w / innerWidth)), (box.scale.y + box.scale.z) / (2 * tan * (s.h / innerHeight)));
    // The nearest corners look biggest, so step back by half the depth and a bit more.
    camera.position.copy(box.position).add(new THREE.Vector3(0.2, 0.5, 0.85).normalize().multiplyScalar(1.1 * far + box.scale.z / 2));
    camera.lookAt(box.position);
  }
  if (camera.aspect !== innerWidth / innerHeight || renderer.domElement.clientWidth !== innerWidth) {
    camera.aspect = innerWidth / innerHeight;
    renderer.setSize(innerWidth, innerHeight);
  }
  camera.updateProjectionMatrix();
  renderer.render(scene, camera);
}

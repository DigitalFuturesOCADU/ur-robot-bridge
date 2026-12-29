// One phone drives the fake robot, through the bridge's room.
//
// The box is the robot's working area from above. Hold a finger in it and the
// tool follows. Lift the finger and the arm pauses.
//
// The room comes from the page's address, which the scanned code fills in.
// Works with p5-phone 1.16.1 and with the server and library that know a room's
// owner. With those, no page can pose as the robot.
//
// Only the driver moves the arm. The first to touch the box drives, or the
// person at the bridge's window gives out turns.

const SEND_EVERY_MS = 50;   // 20 targets a second

let area = null;        // working area in cm: { x0, y0, z0, x1, y1, z1 }, from the bridge
let tool = null;        // where the tool is, in cm
let status = '';        // the bridge's latest words
let pad = { x: 0, y: 0, w: 1, h: 1 };
let touching = false;   // did this touch start inside the box?
let target = null;
let lastSent = 0;
let hasRoom = false;
const stopButton = document.getElementById('stop');
const turnButton = document.getElementById('turn');

function setup() {
  createCanvas(windowWidth, windowHeight);
  textFont('system-ui');
  lockGestures();
  // stop on the press, not the release. click is for screen readers and keyboards
  for (const how of ['pointerdown', 'click']) {
    stopButton.addEventListener(how, () => tell('/stop', []));
  }
  turnButton.addEventListener('click', turnPressed);
  layout();

  // no room in the address means no robot. there is no default to fall back to
  const link = new URLSearchParams(location.search);
  hasRoom = link.has('room') && link.has('shareHost') &&
    shareSetup({ me: { role: 'phone', name: 'Phone' } });
  if (!hasRoom) return;
  enableShareTap('Tap to join');
}

// the screen turns, and the browser's bars come and go
function fitScreen() {
  if (width === innerWidth && height === innerHeight) return;
  resizeCanvas(innerWidth, innerHeight);
  layout();
}

function layout() {
  const h = 64;
  pad = { x: 16, y: 108, w: width - 32, h: height - 2 * h - 124 };
}

// the bridge is one of the guests. only what it says counts.
// in an owned room the server says which one it is. an older server cannot
function robot() {
  if (window.shareOwned) return shareOwner ? shareGuest(shareOwner) : undefined;
  return guests.find((g) => g.role === 'robot');
}

// to the robot alone where the server can do that, else to the whole room
function tell(name, data) {
  if (window.shareOwned) return shareEmit(name, data, { to: shareOwner });
  return shareEmit(name, data);
}

function shareEvent(name, data, from) {
  const r = robot();
  if (!r || from !== r.id) return;
  if (name === '/workspace') {
    const [x0, y0, z0, x1, y1, z1] = data;
    area = { x0, y0, z0, x1, y1, z1 };
  } else if (name === '/state') {
    tool = { x: data[0], y: data[1], z: data[2] };
  } else if (name === '/status') {
    status = data[0];
  }
}

// the largest box with the working area's shape that fits the space
function boxOnScreen() {
  const s = min(pad.w / (area.x1 - area.x0), pad.h / (area.y1 - area.y0));
  const w = s * (area.x1 - area.x0), h = s * (area.y1 - area.y0);
  return { x: pad.x + (pad.w - w) / 2, y: pad.y + (pad.h - h) / 2, w, h };
}

function mousePressed() {
  if (!area) return;
  const b = boxOnScreen();
  touching = mouseX > b.x && mouseX < b.x + b.w && mouseY > b.y && mouseY < b.y + b.h;
}

function mouseReleased() {
  touching = false;
}

function draw() {
  fitScreen();
  background(255);
  fill(0); noStroke(); textAlign(LEFT, TOP);
  const r = shareConnected ? robot() : null;
  updateTurnButton(r);

  if (!hasRoom) return message('This page needs a room. Scan the code to join one.');
  if (!shareConnected) return message('Not in the room.');
  if (!r) return message('The robot is not here. Is the bridge running?');
  if (!area) return message('Waiting for the robot.');

  textSize(24); textStyle(BOLD);
  text(r.name + ': ' + (r.kind === 'fake' ? 'Fake robot' : r.kind), 16, 16);
  textSize(15); textStyle(NORMAL);
  text(r.short + '. ' + who(r), 16, 48);
  text(status, 16, 70, width - 32, 36);

  const b = boxOnScreen();
  target = null;
  if (touching && mouseIsPressed && mayDrive(r)) {
    target = {
      x: map(mouseX, b.x, b.x + b.w, area.x0, area.x1, true),
      y: map(mouseY, b.y + b.h, b.y, area.y0, area.y1, true),
      z: (area.z0 + area.z1) / 2,
    };
    // keep sending while the finger is still. the arm pauses when targets stop
    if (millis() - lastSent >= SEND_EVERY_MS) {
      lastSent = millis();
      // the time lets the bridge drop targets that got held up on the way
      tell('/target', { args: [target.x, target.y, target.z], t: Date.now() });
    }
  }

  noFill(); stroke(0); strokeWeight(2);
  rect(b.x, b.y, b.w, b.h);
  const px = (p) => map(p.x, area.x0, area.x1, b.x, b.x + b.w);
  const py = (p) => map(p.y, area.y0, area.y1, b.y + b.h, b.y);
  if (target) circle(px(target), py(target), 56);
  if (tool) { fill(0); circle(px(tool), py(tool), 22); }
}

function driving(r) {
  return r.driver === shareClientId;
}

function mayDrive(r) {
  return driving(r) || (!r.driver && r.firstTouch);
}

function updateTurnButton(r) {
  turnButton.hidden = !r || (mayDrive(r) && !driving(r));
  if (turnButton.hidden) return;
  const asked = r.asking.includes(shareClientId);
  turnButton.textContent = driving(r) ? 'Give up my turn' : asked ? 'Asked for a turn' : 'Ask for a turn';
}

function turnPressed() {
  const r = robot();
  if (r) tell(driving(r) ? '/drive/give' : '/drive/ask', []);
}

function who(r) {
  if (r.driver === shareClientId) return 'You are driving';
  if (r.driver) return 'Someone else is driving';
  return r.firstTouch ? 'Hold a finger in the box to drive' : 'Turns are given at the bridge';
}

function message(words) {
  textSize(20); textStyle(NORMAL);
  text(words, 16, 24, width - 32);
}

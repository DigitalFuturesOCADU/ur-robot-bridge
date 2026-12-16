// UR Robot Bridge starter for Processing, over OSC.
//
// Change nextTarget() to make your own motion. Everything else talks to the
// bridge, shows what the robot is doing, and gives you Drive, Stop and Resume.
//
// Nothing moves until you turn Drive on, with the D key or the Drive button.
// Space or the Stop button sends /stop and turns Drive off. R or Resume sends /resume,
// which clears a stop this sketch made. A stop made in the bridge's window is
// cleared there.
//
// Positions are in centimetres in the robot's base frame. The window shows the
// working area from above: screen right is +x, screen up is +y.
//
// Needs the oscP5 library: Sketch > Import Library > Manage Libraries, search
// for oscP5 and install it.

import oscP5.*;
import netP5.*;

OscP5 osc;
NetAddress bridge = new NetAddress("127.0.0.1", 9000);   // the bridge listens here
final int LISTEN_PORT = 9001;                           // and answers here
final int SEND_EVERY_MS = 33;                           // about 30 targets a second

// The working area in cm. The sketch asks the bridge for the real one.
float[] boxMin = {-40, -90, 15};
float[] boxMax = {40, -40, 65};
boolean gotBox = false;
int lastAsk = -10000;

boolean driving = false;     // targets are sent only while this is on
int lastSent = 0;

// What the bridge last told us. oscEvent() fills these in.
float[] robot = null;        // tool position in cm, from /state
String mode = "";
boolean busy = false;
String status = "";
int lastHeard = -10000;      // millis() when the last /state came in

// The on-screen buttons: x, y, width, height.
int[] driveButton = {10, 50, 80, 26};
int[] stopButton = {100, 50, 80, 26};
int[] resumeButton = {190, 50, 80, 26};

void setup() {
  size(600, 400);
  osc = new OscP5(this, LISTEN_PORT);
}

// Your motion goes here. Return a point in cm, {x, y, z}, or add the tool's
// angle in degrees as {x, y, z, yaw} or {x, y, z, yaw, tiltX, tiltY}. Return null to send
// nothing, and the arm pauses a quarter of a second later.
//
// This one follows the mouse over the window at the middle height.
float[] nextTarget() {
  if (!mouseInside) return null;
  // Screen y grows downward, robot +y points away from the table, so flip it.
  return new float[] {
    map(mouseX, 0, width, boxMin[0], boxMax[0]),
    map(mouseY, height, 0, boxMin[1], boxMax[1]),
    (boxMin[2] + boxMax[2]) / 2,
  };
}

void draw() {
  background(250);

  // OSC has no connection, so ask for the box every 2 seconds until it comes.
  if (!gotBox && millis() - lastAsk > 2000) {
    lastAsk = millis();
    send("/workspace");
  }

  float[] target = driving ? nextTarget() : null;
  if (target != null && millis() - lastSent >= SEND_EVERY_MS) {
    lastSent = millis();
    send("/target", target);
  }

  if (target != null) drawPoint(target, color(200, 80, 26), false);
  if (robot != null) drawPoint(robot, color(31, 111, 107), true);
  drawButton(driveButton, driving ? "Drive: on" : "Drive: off", driving);
  drawButton(stopButton, "Stop", false);
  drawButton(resumeButton, "Resume", false);
  drawText();
}

void keyPressed() {
  if (key == ' ') stopArm();
  if (key == 'd' || key == 'D') driving = !driving;
  if (key == 'r' || key == 'R') send("/resume");
}

void mousePressed() {
  if (inside(driveButton)) driving = !driving;
  if (inside(stopButton)) stopArm();
  if (inside(resumeButton)) send("/resume");
}

void stopArm() {
  driving = false;
  send("/stop");
}

// Is the mouse over the window? Processing keeps the last mouseX and mouseY
// after the mouse leaves, so track it here.
boolean mouseInside = false;
void mouseMoved() { mouseInside = true; }
void mouseDragged() { mouseInside = true; }
void mouseExited() { mouseInside = false; }

// Drawing

void drawPoint(float[] p, int c, boolean filled) {
  float sx = map(p[0], boxMin[0], boxMax[0], 0, width);
  float sy = map(p[1], boxMin[1], boxMax[1], height, 0);
  float size = map(p[2], boxMin[2], boxMax[2], 12, 40);   // bigger when higher
  if (filled) {
    noStroke();
    fill(c);
  } else {
    noFill();
    stroke(c);
    strokeWeight(2);
  }
  circle(sx, sy, size);
}

void drawButton(int[] b, String label, boolean on) {
  stroke(120);
  strokeWeight(1);
  fill(on ? color(31, 111, 107) : color(235));
  rect(b[0], b[1], b[2], b[3], 4);
  fill(on ? 255 : 30);
  textSize(13);
  textAlign(CENTER, CENTER);
  text(label, b[0] + b[2] / 2, b[1] + b[3] / 2);
  textAlign(LEFT, BASELINE);
}

boolean inside(int[] b) {
  return mouseX >= b[0] && mouseX <= b[0] + b[2] && mouseY >= b[1] && mouseY <= b[1] + b[3];
}

void drawText() {
  noStroke();
  fill(30);
  textSize(13);
  boolean hearing = millis() - lastHeard < 1000;
  text(hearing ? "Hearing the bridge" : "No reply from the bridge. Is UR Robot Bridge open?", 10, 20);
  if (robot != null) {
    text("Mode: " + mode + (busy ? " (busy)" : "") + "   Tool at " + nf(robot[0], 0, 1) + ", " + nf(robot[1], 0, 1) + ", " + nf(robot[2], 0, 1) + " cm", 10, 38);
  }
  text(driving ? "Driving. Space or Stop to stop." : "Press D or Drive to send targets. R or Resume after a stop.", 10, height - 30);
  text(status, 10, height - 12);
}

// Talking to the bridge

void send(String address, float... args) {
  OscMessage m = new OscMessage(address);
  for (float a : args) m.add(a);   // numbers go as floats
  osc.send(m, bridge);
}

// oscP5 calls this, on its own thread, for every message from the bridge.
void oscEvent(OscMessage m) {
  if (m.checkAddrPattern("/state")) {
    // x y z, mode, busy, yaw, tilt_x, tilt_y
    robot = new float[] {num(m, 0), num(m, 1), num(m, 2)};
    mode = m.get(3).stringValue();
    busy = num(m, 4) == 1;
    lastHeard = millis();
  } else if (m.checkAddrPattern("/status")) {
    status = m.get(0).stringValue();
  } else if (m.checkAddrPattern("/workspace")) {
    // min x y z, max x y z
    boxMin = new float[] {num(m, 0), num(m, 1), num(m, 2)};
    boxMax = new float[] {num(m, 3), num(m, 4), num(m, 5)};
    gotBox = true;
  }
}

// Read argument i as a float, whether it was sent as a float or an int.
float num(OscMessage m, int i) {
  char type = m.typetag().charAt(i);
  if (type == 'i') return m.get(i).intValue();
  if (type == 'd') return (float) m.get(i).doubleValue();
  return m.get(i).floatValue();
}

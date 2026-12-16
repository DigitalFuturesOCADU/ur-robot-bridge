// Follow the mouse: a Processing sender for UR Robot Bridge, over OSC.
//
// The window is the working area seen from above. While the mouse is over the
// window, the sketch sends its position as a /target, 30 times a second. The
// mouse wheel or the up and down arrow keys set the height. Move the mouse off
// the window and the targets stop, so the bridge pauses the arm. Space sends
// /stop, R sends /resume. /resume only clears a stop this sketch made with
// /stop. A stop pressed in the bridge's window, or one from the robot, is
// cleared in the window.
//
// Targets are in centimetres in the robot's base frame, the same axes and
// origin as the pendant's Base view. The pendant shows millimetres, so divide
// its numbers by 10. The dot shows where the robot's tool actually is, from the
// /state messages the bridge sends back.
//
// Needs the oscP5 library: Sketch > Import Library > Manage Libraries, search
// for oscP5 and install it.

import oscP5.*;
import netP5.*;

OscP5 osc;
NetAddress bridge = new NetAddress("127.0.0.1", 9000);   // the bridge listens here
final int LISTEN_PORT = 9001;                           // and answers here

// The working area in cm. These are starting values. The sketch asks the
// bridge for the real box with /workspace and uses the reply.
float[] boxMin = {-40, -90, 15};
float[] boxMax = {40, -40, 65};
boolean gotBox = false;
int lastAsk = -10000;

float zCm = 40;              // target height in cm, set with the wheel or arrows
boolean mouseInside = false;

// What the bridge last told us. oscEvent() fills these in.
float[] robot = null;        // tool position in cm, from /state
String mode = "";
boolean busy = false;
String status = "Waiting for the bridge...";
int lastHeard = -10000;      // millis() when the last /state came in

void setup() {
  size(600, 400);
  frameRate(30);             // one target per frame, so 30 a second
  osc = new OscP5(this, LISTEN_PORT);
  zCm = (boxMin[2] + boxMax[2]) / 2;
}

void draw() {
  background(250);
  drawGrid();

  // OSC has no connection, so ask for the box every 2 seconds until it comes.
  if (!gotBox && millis() - lastAsk > 2000) {
    lastAsk = millis();
    osc.send(new OscMessage("/workspace"), bridge);
  }

  if (mouseInside) {
    // Screen right is +x. Screen y grows downward, but +y in the robot's base
    // frame points away from the table, so the top of the window is boxMax y.
    float x = map(mouseX, 0, width, boxMin[0], boxMax[0]);
    float y = map(mouseY, height, 0, boxMin[1], boxMax[1]);
    OscMessage m = new OscMessage("/target");
    m.add(x);
    m.add(y);
    m.add(zCm);
    osc.send(m, bridge);

    noFill();
    stroke(200, 80, 26);
    strokeWeight(2);
    circle(mouseX, mouseY, 24);
  }

  if (robot != null) {
    noStroke();
    fill(31, 111, 107);
    float size = map(robot[2], boxMin[2], boxMax[2], 12, 42);   // bigger when higher
    circle(map(robot[0], boxMin[0], boxMax[0], 0, width), map(robot[1], boxMin[1], boxMax[1], height, 0), size);
  }

  noStroke();
  fill(30);
  textSize(13);
  boolean hearing = millis() - lastHeard < 1000;
  text(hearing ? "Hearing the bridge" : "No reply from the bridge. Is UR Robot Bridge open?", 10, 20);
  if (robot != null) {
    text("Mode: " + mode + (busy ? " (busy)" : "") + "   Tool at " + nf(robot[0], 0, 1) + ", " + nf(robot[1], 0, 1) + ", " + nf(robot[2], 0, 1) + " cm", 10, 38);
  }
  text("Height " + nf(zCm, 0, 1) + " cm. Wheel or arrows to change. Space stops, R resumes.", 10, height - 30);
  text(status, 10, height - 12);
}

void mouseMoved() { mouseInside = true; }
void mouseDragged() { mouseInside = true; }
void mouseExited() { mouseInside = false; }

void mouseWheel(MouseEvent e) {
  zCm = constrain(zCm - e.getCount(), boxMin[2], boxMax[2]);
}

void keyPressed() {
  if (key == ' ') osc.send(new OscMessage("/stop"), bridge);
  if (key == 'r' || key == 'R') osc.send(new OscMessage("/resume"), bridge);
  if (keyCode == UP) zCm = constrain(zCm + 1, boxMin[2], boxMax[2]);
  if (keyCode == DOWN) zCm = constrain(zCm - 1, boxMin[2], boxMax[2]);
}

void drawGrid() {
  stroke(225);
  strokeWeight(1);
  for (int i = 1; i < 10; i++) {
    line(i * width / 10.0, 0, i * width / 10.0, height);
    line(0, i * height / 10.0, width, i * height / 10.0);
  }
}

// Messages from the bridge. oscP5 calls this on its own thread.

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
    zCm = constrain(zCm, boxMin[2], boxMax[2]);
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

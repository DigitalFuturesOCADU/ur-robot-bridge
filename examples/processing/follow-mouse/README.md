# Follow the mouse (Processing)

Moves the arm's tool to follow the mouse, inside the workspace box. It does the same as the [p5.js follow-mouse](../../p5js/follow-mouse/), but over OSC.

1. Open UR Robot Bridge. On a laptop without an arm it runs the fake robot.
2. In Processing, install the **oscP5** library: Sketch > Import Library > Manage Libraries, search for oscP5, Install.
3. Open `follow_mouse/follow_mouse.pde` and press Run.
4. Move the mouse over the window. The orange ring is the target you send. The green dot is where the tool is, from the bridge's `/state` messages.

The mouse wheel or the up and down arrow keys set the height. Move the mouse off the window and the targets stop. After a quarter of a second the bridge pauses the arm, and it carries on when targets come back. A target far from the tool starts a slow approach. Space stops and latches. R resumes, but only after a stop this sketch made.

The sketch sends to port 9000 and listens on port 9001. Only one program can listen on 9001 at a time, so close other OSC senders (TouchDesigner, Max, another sketch) first. If the sketch prints that it cannot bind the port, that is the reason.

OSC has no connection, so the bridge does not send the box when the sketch starts. The sketch sends `/workspace` every 2 seconds until a reply comes, and maps the window to the box in the reply.

The window is the box seen from above, with screen right as +x and screen up as +y in the robot base frame. Check that this matches the room before using it on an arm.

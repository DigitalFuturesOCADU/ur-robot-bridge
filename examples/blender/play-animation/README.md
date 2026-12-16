# Play an animation on the robot (Blender)

Animate an object in Blender, then play that motion on the robot's tool. The script checks the path first and refuses one the bridge would not follow.

Works in Blender 4.2 and later, run from the Text Editor.

## Set up

1. Open UR Robot Bridge. On a laptop without an arm it runs a fake robot.
2. In Blender, add an object named `Target` and animate its position over the scene's frame range. Keep it inside the box. The usual lab box is x from -0.4 to 0.4 m, y from -0.9 to -0.4 m, and z from 0.15 to 0.65 m.
3. Optional: add an empty named `RobotBase` where the robot's base is. Positions are then measured from it. Without it they are measured from the world origin.
4. Open `play_to_robot.py` in the Text Editor and press **Run Script**.
5. In the 3D View, press N and open the **UR Bridge** tab. It says whether it can hear the bridge, and shows the arm's mode.
6. Press **Start**.

Start then does four things:

1. Samples where `Target` is, 30 times a second of animation, over the frame range (or the preview range, if it is on).
2. Asks the bridge for its box, and refuses the path if a point leaves the box or a step between two samples is more than 5 cm. The message says when and where.
3. Moves the arm to the first point with `/move`, and waits for the bridge to say `Arrived`.
4. Streams the rest as `/target`, 30 a second, and plays the animation in the viewport at the same time.

**Stop** sends `/stop`. **Resume** sends `/resume`, which clears a stop this script made. A stop made in the bridge's window is cleared there.

## Things to know

- **Blender and the robot use the same axes.** Both are Z up and right-handed. Blender is in metres and the bridge in centimetres, so the script multiplies by 100. With `RobotBase`, its X, Y and Z arrows are the robot's x, y and z. The table is at negative y. Its scale is ignored.
- **The arm cannot go faster than the bridge's cap**, usually 25 cm/s. The script warns when parts of the path are faster. The arm then lags behind there, and the timing will not match the viewport.
- **A step over 5 cm in one sample is refused.** That is 1.5 m/s. Cuts, teleports and very fast moves in the animation do this. Smooth the curve or slow it down.
- **When the path ends, the targets stop**, so the bridge pauses the arm where it is.
- **Only one program can listen on port 9001**, where the bridge's replies arrive. If the panel says the port is in use, close the other program (TouchDesigner, Max, another script) and run the script again.
- Running the script again replaces the old panel and closes its port.

## How it works

Blender's Python has no python-osc, so `play_to_robot.py` encodes OSC by hand with `struct` and sends it with `socket` to `127.0.0.1` port 9000. A timer from `bpy.app.timers` runs 30 times a second on Blender's main thread. It reads the bridge's replies from port 9001 without waiting, and steps through the four stages above. The path it sends is the one it checked.

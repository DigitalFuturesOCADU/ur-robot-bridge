# Follow noise (TouchDesigner)

A Noise CHOP wanders slowly around the working area, and the arm's tool follows it. TouchDesigner sends each point to UR Robot Bridge as a `/target` over OSC, 30 times a second, only while the **drive** button is on.

`follow_noise.tox` holds the whole network in a Base COMP. It was saved with TouchDesigner 2025.33070, so use that build or a newer one. The `.py` files are copies of the Python in its three DATs, and the steps below build the same network by hand.

## Use the .tox

1. Open UR Robot Bridge. On a laptop without an arm it runs the fake robot.
2. In TouchDesigner, drag `follow_noise.tox` from the Finder or Explorer into the network. A `follow_noise` component appears with drive off.
3. Double-click it (or select it and press `i`) to go inside, where the buttons and the `robot` table are. Press `u` to go back up.

## Or build the network by hand

1. Open UR Robot Bridge.
2. In TouchDesigner, add a Base COMP and name it `follow_noise`. Double-click it to go inside and put every operator below there. Press Tab to add an operator, and click its name to rename it. TouchDesigner names new operators `button1`, `execute1` and so on, so rename each one exactly as in the table, because the scripts find each other by name.
3. Add these operators, with these names and parameters:

   | Name | Operator | Parameters |
   |---|---|---|
   | `noise1` | Noise CHOP | Channel Names `x y z`, Period `8`, Time Slice on |
   | `oscout1` | OSC Out DAT | Network Address `127.0.0.1`, Port `9000` |
   | `oscin1` | OSC In DAT | Port `9001` |
   | `robot` | Table DAT | none, the scripts fill it |
   | `drive` | Button COMP | Button Type `Toggle Down`, Label `drive` |
   | `stop` | Button COMP | Button Type `Momentary`, Label `stop` |
   | `resume` | Button COMP | Button Type `Momentary`, Label `resume` |
   | `send_target` | Execute DAT | Start on, Create on, Frame Start on |
   | `buttons` | Panel Execute DAT | Panels `stop resume`, Panel Value `state`, Off to On on |

4. Put the code in the DATs. To fill a DAT, right-click it, choose Edit Contents, replace everything with the file's text, and save.
   - `send_target`: paste `send_target.py`.
   - `buttons`: paste `buttons.py`.
   - The OSC In DAT comes with a docked `oscin1_callbacks` DAT. Paste `osc_in_callbacks.py` into it.
5. Go back up with `u`, right-click `follow_noise`, choose Save Component .tox, and save it into this folder. Drive starts off each time the project opens and each time the `.tox` is dropped in, and the box is asked for again.

## Run it

1. Look at the `robot` table. Within a couple of seconds it shows `bridge answering`, the `mode`, the `tool` position, and `box_min` and `box_max` from the bridge. A `status` row appears the next time the bridge reports something. If it says `no reply`, check the bridge is open.
2. Click **drive** to turn it on. The tool starts a slow approach to the first point, then follows the noise. Watch the bridge's window.
3. Click **drive** again to stop sending. A quarter of a second later the bridge pauses the arm where it is.
4. **stop** turns drive off and sends `/stop`. **resume** sends `/resume`, which clears a stop this project made. A stop pressed in the bridge's window is cleared there.

To click a button in the network, its node viewer has to be on and active. In the `.tox` they already are. If a click selects the node instead of pressing the button, turn on the node's viewer and Viewer Active flags at its lower right.

## Change it

- Period sets how slowly the noise wanders. A bigger number is slower and smoother.
- Replace `next_target()` in `send_target` with your own motion. It returns `[x, y, z]` in centimetres, or `None` to pause. Read any CHOP with `op('name')['channel'].eval()` and map it into `box()`.
- Positions are in centimetres in the robot's base frame: x sideways along the table, y negative toward the table, z up.
- When drive turns on far from the first point, the bridge approaches at 5 cm/s and follows once the tool is within 5 cm. Motion faster than that at the start is never caught, so start slowly.

## Good to know

- Send x, y and z together in one message with the OSC Out DAT's `sendOSC()`, as `send_target` does. An OSC Out CHOP sends each channel as its own address, which the bridge does not read.
- `send_target` runs once per TouchDesigner frame and sends at most every 0.03 s. At 60 fps that is 30 targets a second. If the project slows below about 20 fps the arm moves unevenly, and a frame longer than a quarter of a second pauses it.
- Only one program can listen on UDP port 9001 at a time. Close Processing sketches, Max patches or other projects that use it, or the OSC In DAT gets nothing. Keep one copy of this network, or of the starter, in a project.

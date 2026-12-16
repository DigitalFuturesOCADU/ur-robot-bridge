# TouchDesigner starter

A small TouchDesigner network connected to UR Robot Bridge over OSC, ready for your own motion.

`ur_bridge_starter.tox` holds the whole network in a Base COMP. It was saved with TouchDesigner 2025.33070, so use that build or a newer one. The `.py` files are copies of the Python in its three DATs, and the steps below build the same network by hand.

## Use the .tox

1. Open UR Robot Bridge. Away from the lab it runs a fake robot.
2. In TouchDesigner, drag `ur_bridge_starter.tox` from the Finder or Explorer into the network. A `ur_bridge_starter` component appears with drive off.
3. Double-click it (or select it and press `i`) to go inside, where the buttons and the `robot` table are. Press `u` to go back up.

## Or build the network by hand

1. Open UR Robot Bridge.
2. In TouchDesigner, add a Base COMP and name it `ur_bridge_starter`. Double-click it to go inside and put every operator below there. Press Tab to add an operator, and click its name to rename it. TouchDesigner names new operators `button1`, `execute1` and so on, so rename each one exactly as in the table, because the scripts find each other by name.
3. Add these operators, with these names and parameters:

   | Name | Operator | Parameters |
   |---|---|---|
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
5. Go back up with `u`, right-click `ur_bridge_starter`, choose Save Component .tox, and save it into this folder. Drive starts off each time the project opens and each time the `.tox` is dropped in, and the box is asked for again.

## Run it

1. Look at the `robot` table. Within a couple of seconds it shows the box from the bridge, the `mode` and the `tool` position. A `status` row appears the next time the bridge reports something. If it says `no reply`, check the bridge is open.
2. Click **drive**. The tool approaches slowly, then goes round a circle in the middle of the box once every 30 seconds. Click it again and the arm pauses.
3. **stop** turns drive off and sends `/stop`. **resume** clears that stop.

To click a button in the network, its node viewer has to be on and active. In the `.tox` they already are. If a click selects the node instead of pressing the button, turn on the node's viewer and Viewer Active flags at its lower right.

Change `next_target()` in `send_target` to make your own motion. It returns `[x, y, z]` in centimetres, or `None` to pause. Start slowly: when drive turns on far from the first point, the bridge approaches at 5 cm/s and only follows once the tool is within 5 cm. The follow-noise example in the bridge's `examples/touchdesigner` folder follows a Noise CHOP instead.

Keep one copy of this network, or of the follow-noise example, in a project. Only one can listen on port 9001.

`AGENTS.md` tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the folder.

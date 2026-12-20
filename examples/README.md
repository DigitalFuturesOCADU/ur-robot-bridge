# Examples

Finished senders to learn from. Open UR Robot Bridge first. On a laptop without an arm it runs the fake robot.

| Tool | Example | What it shows |
|---|---|---|
| p5.js | [send-one-point](p5js/send-one-point/) | One `/move`, and the bridge's replies |
| p5.js | [slow-generator](p5js/slow-generator/) | A new point every two seconds |
| p5.js | [follow-mouse](p5js/follow-mouse/) | Streaming `/target` from the mouse |
| Processing | [follow-mouse](processing/follow-mouse/) | The same over OSC |
| TouchDesigner | [follow-noise](touchdesigner/follow-noise/) | A Noise CHOP streamed as `/target` |
| Unity | [follow-object](unity/follow-object/) | The tool follows a GameObject |
| Blender | [play-animation](blender/play-animation/) | An animated object's path played on the arm |
| Python | [send_points, figure_eight](python/) | Points one at a time, and a streamed figure eight |
| three.js | [drag-target](threejs/drag-target/) | Drag a target in 3D |
| Arduino | [five small examples](arduino/) | A knob and button that move the tool, and an LED that follows it, through p5.js, three.js or TouchDesigner |

To start your own project, copy a starter from [templates/](../templates/).

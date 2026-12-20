# Arduino with the robot

Small examples that connect an Arduino to the robot through UR Robot Bridge. The Arduino talks to a page or a project on the laptop, and that talks to the bridge.

| Arduino sketch | Goes with | What it does |
|---|---|---|
| `arduino/knob_usb` | `p5js/knob-to-robot-usb` | Hold a button and turn a knob: the tool slides from side to side |
| `arduino/knob_usb` | `threejs/knob-to-robot-usb` | The same knob moves the tool around a circle, in a 3D view |
| `arduino/knob_usb` | `touchdesigner/knob-to-robot-usb` | The p5.js example, in TouchDesigner |
| `arduino/knob_bluetooth` | `p5js/knob-to-robot-bluetooth` | The p5.js example, with no cable |
| `arduino/light_usb` | `p5js/robot-to-light-usb` | The other way around: the higher the tool is, the brighter an LED |

Start with `knob_usb` and `p5js/knob-to-robot-usb`.

## Boards and wiring

The sketches are written for an Arduino UNO R4 WiFi. They also build for the Adafruit ESP32 Feather V2: change the pin at the top of the sketch.

| Part | UNO R4 WiFi | ESP32 Feather V2 |
|---|---|---|
| Knob, outer leg 1 | GND | GND |
| Knob, middle leg | A0 | A0 |
| Knob, outer leg 2 | 5V | 3V |
| Button, leg 1 | 2 | 27 |
| Button, leg 2 | GND | GND |
| LED, long leg | 9 | 33 |
| LED, short leg | 220 ohm resistor, then GND | 220 ohm resistor, then GND |

On the Feather use 3V for the knob, never the USB pin: 5 volts can damage its inputs. Change the LED pin before you upload `light_usb` to it, because the Feather has no pin 9.

## Run it

1. Open UR Robot Bridge. On a laptop without an arm it runs the fake robot.
2. Upload the Arduino sketch, then close the Serial Monitor. Only one program can use the port at a time.
3. Open the example, and connect:
   - **p5.js**: open `index.html` in Chrome or Edge and press Connect Arduino. Pick the port, or for Bluetooth pick `Board-` and your number.
   - **three.js**: in its folder run `python3 -m http.server 8000`, then open <http://localhost:8000> in Chrome or Edge. The Live Server extension in VS Code works too.
   - **TouchDesigner**: see the README in its folder.
4. Hold the button and turn the knob.

Let go of the button and the page stops sending, so the bridge pauses the arm. The same happens if the cable comes out or the board loses power. The button is a convenience, not a safety device.

Keep the page in front while you use it. A browser slows down a hidden tab, and the arm pauses.

## Bluetooth

- Install **ArduinoBLE** from the Library Manager.
- Change `BOARD_NUMBER` to three digits of your own, in the Arduino sketch and at the top of `sketch.js`. Every board in the room needs a different one.
- Open the page on the laptop that runs the bridge. The bridge only listens to that laptop, so a phone cannot drive the arm this way.
- On a Mac, allow Chrome to use Bluetooth in System Settings > Privacy & Security.

## Change it

- **Another sensor**: anything you can read with `analogRead()` can replace the knob. Keep sending one line, `number,0` or `number,1`.
- **Another motion**: change `goal` in `moveRobot()`. `maxStep` sets how fast the target may move. The bridge has its own limits as well.
- **Another response**: change `chooseBrightness()` in `robot-to-light-usb`. It can use `robot.x`, `robot.mode` or `gripper.holding`.
- **More than one number**: join them with commas, `512,300,1`, and split them the same way on the other side.

The bridge's messages are listed at <https://digitalfuturesocadu.github.io/ur-robot-bridge/messages.html>.

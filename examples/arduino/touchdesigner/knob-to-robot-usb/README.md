# Knob to robot (TouchDesigner)

Hold a button on the Arduino and turn a knob, and the robot's tool slides from side to side. Works with the `knob_usb` Arduino sketch.

TouchDesigner reads an Arduino with its **Serial DAT**, which is built in. `knob_to_robot.tox` holds the whole network. It was saved with TouchDesigner 2025.33070, so use that build or a newer one. The `.py` files are copies of the Python in its DATs.

## Use it

1. Open UR Robot Bridge. On a laptop without an arm it runs the fake robot.
2. Upload `knob_usb` to the Arduino, and close the Serial Monitor.
3. Drag `knob_to_robot.tox` into the network, and double-click it to go inside.
4. Select `serial1`. Choose the Arduino in **Port**, then turn **Active** on. The `arduino` table shows the knob and the button.
5. Check that the `robot` table says `bridge answering`.
6. Click **drive**, then hold the button on the Arduino and turn the knob.

**stop** turns drive off and sends `/stop`. **resume** clears a stop this project made. A stop pressed in the bridge's window is cleared there.

Turn `serial1`'s Active off before you upload to the Arduino again: only one program can use the port.

## How it works

- `serial1` gets one line at a time from the Arduino, such as `512,1`. Its settings are One Per Line and 115200 baud, the same speed as the sketch.
- `serial1_callbacks` splits each line and writes it to the `arduino` table.
- `send_target` turns the knob into a point in `next_target()`, and sends it to the bridge. Change `next_target()` to make your own motion.
- If no line comes for 0.3 seconds, for example because the cable is out, it stops sending and the bridge pauses the arm.

## Send something back to the Arduino

One line of Python writes to the Arduino through the same Serial DAT. With the `light_usb` sketch on the board, this sets its LED to half brightness:

```python
op('serial1').send('128', terminator='\n')
```

## Good to know

- End each line from the Arduino with `Serial.print("\n")`, as `knob_usb` does. `Serial.println()` sends an extra character that TouchDesigner reads as a blank line.
- TouchDesigner also has a **firmata** component, in the Palette under Tools. With the StandardFirmata sketch on the board it reads and sets pins with no Arduino code of your own.
- TouchDesigner has no Bluetooth operator. Use a USB cable.

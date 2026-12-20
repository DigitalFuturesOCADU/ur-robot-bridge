/*
Light over USB

Waits for one number from the laptop, 0 to 255, and sets the brightness of an
LED with it. Each number ends with a new line:

  128

Works with the example p5js/robot-to-light-usb.

Wiring
- LED: the long leg to the LED pin, the short leg to a 220 ohm resistor, and
  the other end of the resistor to GND.

Close the Serial Monitor before you connect from the laptop: only one program
can use the port at a time.
*/

int ledPin = 9;   //UNO R4: 9. ESP32 Feather V2: change this to 33

void setup()
{
  Serial.begin(115200);
  Serial.setTimeout(50);  //how long readStringUntil() waits for the rest of a line

  pinMode(ledPin, OUTPUT);
}

void loop()
{
  //wait until a line has started to arrive
  if (Serial.available() > 0)
  {
    String line = Serial.readStringUntil('\n');
    line.trim();

    if (line.length() > 0)
    {
      int brightness = constrain(line.toInt(), 0, 255);
      analogWrite(ledPin, brightness);
    }
  }
}

/*
Knob over USB

Reads a knob and a button, and sends them to the laptop over the USB cable as
one line, about 30 times a second:

  512,1

The first number is the knob, 0 to 1023. The second is the button, 1 while it
is held and 0 when it is not.

Works with these examples:
  p5js/knob-to-robot-usb
  threejs/knob-to-robot-usb
  touchdesigner/knob-to-robot-usb

Wiring
- Knob (potentiometer): one outer leg to GND, the other outer leg to 5V on an
  UNO R4 or to 3V on an ESP32 Feather, the middle leg to A0.
- Button: one leg to the button pin, the other leg to GND.

Close the Serial Monitor before you connect from the laptop: only one program
can use the port at a time.
*/

int knobPin = A0;
int buttonPin = 2;   //UNO R4: 2. ESP32 Feather V2: change this to 27

void setup()
{
  Serial.begin(115200);

  pinMode(buttonPin, INPUT_PULLUP);  //the pin reads LOW while the button is held
  analogReadResolution(10);          //0 to 1023 on every board
}

void loop()
{
  int knob = analogRead(knobPin);

  int button = 0;
  if (digitalRead(buttonPin) == LOW)
  {
    button = 1;
  }

  //one line: the knob, a comma, the button, a new line
  Serial.print(knob);
  Serial.print(",");
  Serial.print(button);
  Serial.print("\n");

  delay(30);
}

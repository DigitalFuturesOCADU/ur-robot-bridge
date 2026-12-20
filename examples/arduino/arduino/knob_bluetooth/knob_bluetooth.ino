/*
Knob over Bluetooth

The same knob and button as knob_usb, and the same line, sent over Bluetooth
20 times a second instead of through the cable:

  512,1

The first number is the knob, 0 to 1023. The second is the button, 1 while it
is held and 0 when it is not.

Works with the example p5js/knob-to-robot-bluetooth.

Before you upload
- Change BOARD_NUMBER below to your own three digits, and put the same number
  in the p5 sketch. Every board in the room needs a different one.

Wiring
- Knob (potentiometer): one outer leg to GND, the other outer leg to 5V on an
  UNO R4 or to 3V on an ESP32 Feather, the middle leg to A0.
- Button: one leg to the button pin, the other leg to GND.

Needs the ArduinoBLE library (Library Manager).
*/

#include <ArduinoBLE.h>

//your board number: three digits, from 001 to 999
#define BOARD_NUMBER "900"

int knobPin = A0;
int buttonPin = 2;   //UNO R4: 2. ESP32 Feather V2: change this to 27

unsigned long lastSend = 0;
int sendEvery = 50;  //milliseconds

//the Bluetooth addresses. Both end in your board number
BLEService boardService("19b10000-e8f2-537e-4f6c-d104768a1" BOARD_NUMBER);
BLEStringCharacteristic lineCharacteristic("19b10005-e8f2-537e-4f6c-d104768a1" BOARD_NUMBER, BLERead | BLENotify, 20);

void setup()
{
  Serial.begin(115200);

  pinMode(LED_BUILTIN, OUTPUT);
  pinMode(buttonPin, INPUT_PULLUP);  //the pin reads LOW while the button is held
  analogReadResolution(10);          //0 to 1023 on every board

  startBluetooth();
  BLE.setLocalName("Board-" BOARD_NUMBER);
  BLE.setAdvertisedService(boardService);
  boardService.addCharacteristic(lineCharacteristic);
  BLE.addService(boardService);
  BLE.advertise();

  Serial.println("Board-" BOARD_NUMBER " is waiting for a laptop");
}

void loop()
{
  //let Bluetooth do its work, every time through the loop
  BLE.poll();

  //the board's own LED is on while a laptop is connected
  if (BLE.connected())
  {
    digitalWrite(LED_BUILTIN, HIGH);
  }
  else
  {
    digitalWrite(LED_BUILTIN, LOW);
  }

  if (millis() - lastSend >= sendEvery)
  {
    lastSend = millis();

    int knob = analogRead(knobPin);
    int button = 0;
    if (digitalRead(buttonPin) == LOW)
    {
      button = 1;
    }

    //send every time, even when nothing has changed. The p5 sketch uses this
    //to tell that the board is still there.
    lineCharacteristic.writeValue(String(knob) + "," + String(button));
  }
}

//You don't need to change anything below here. It starts Bluetooth.

void waitAndBlink()
{
  Serial.println("Bluetooth did not start. Unplug the board, plug it back in, and try again.");
  while (true)
  {
    digitalWrite(LED_BUILTIN, !digitalRead(LED_BUILTIN));
    delay(100);
  }
}

#if defined(ARDUINO_UNOR4_WIFI)
//The UNO R4's radio is a second chip that does not restart when you upload.
//If it is stuck from the last sketch, this restarts it, which takes a few seconds.
#include <WiFiS3.h>
extern ModemClass modem;

void startBluetooth()
{
  if (BLE.begin())
  {
    return;
  }
  Serial.println("Restarting the radio...");
  std::string reply = "";
  modem.write(std::string(PROMPT(_RESET)), reply, CMD(_RESET));
  for (int i = 0; i < 10; i++)
  {
    delay(1000);
    if (BLE.begin())
    {
      return;
    }
  }
  waitAndBlink();
}
#else
void startBluetooth()
{
  if (!BLE.begin())
  {
    waitAndBlink();
  }
}
#endif

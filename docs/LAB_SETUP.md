# Lab setup

What to check and configure on the arms before the bridge is used. Facts here come from the research in `docs/research/` and should be confirmed on the actual arms.

## 1. Record each arm (about five minutes at each pendant)

Take a photo of each item.

- **Software version.** Menu in the top-right corner of PolyScope, then About.
- **Safety checksum.** The small code in the top-right corner.
- **Network services.** Settings, then Security, then Services (from PolyScope 5.17). Older versions may not have this screen.
- **Control box label.** Model and serial. PolyScope X only runs on a CB5.6 box.
- **Arm serial.** On the label at the base. Arms from serial 20245202450 onward have a female tool connector, earlier arms a male one. The 2022 arms should be male.

## 2. Update the software

- PolyScope 5.17.0 to 5.25.0 is covered by a UR safety notice (March 2026). Services shown as disabled can stay running, and remote commands may not be rejected during manual pendant use.
- CVE-2026-8153 is an unauthenticated command injection in the Dashboard Server before 5.25.1.
- Target **5.26 LTS** on both arms. Arms bought in 2022 and never updated are likely below 5.17. They avoid the safety notice but still have the CVE, and network services may be on by default.

## 3. Network

- One small switch per arm, no uplink, no link between the arms.
- A fixed IP plan per arm, written on a setup card kept at the arm.
- Enable only the network services the bridge needs, limited to that arm's subnet.
- Students need an Ethernet adapter and a static IP. The setup card should cover macOS and Windows.

## 4. Safety configuration

- Speed and force limits, reduced mode, and safety planes are part of the installation file and are protected by the safety password.
- They can be prepared in URSim and copied to the arm on USB, but each arm asks for confirmation on its own pendant. The Dashboard Server refuses to load an installation that needs safety confirmation, so a laptop cannot push new limits by itself.
- Expect one installation file per arm, because safety planes depend on where each arm sits.
- Write each arm's safety checksum on its setup card so anyone can check that nothing changed.
- Network, services, and passwords are general settings and are likely set separately on each pendant. Not confirmed.
- **To do (maintainer).** The URSim used for development has its safety configuration confirmed with URSim's factory defaults (tool speed 1.5 m/s, force 150 N, and so on), only so RTDE would stream data. Replace it with the lab's real safety settings once they are chosen, so simulation runs under the same limits as the arms.

## 5. Robotiq gripper

- The arms carry a Robotiq 2F-140 on the e-Series wrist coupling, so it uses the tool connector.
- Install the Robotiq Grippers URCap (UCG-3.48.0 or later for PolyScope 5.25.1+), then set Installation > General > Tool I/O > Controlled by to `Robotiq_Grippers`. That switches the tool connector to the communication interface at 24 V.
- The URCap listens on port 63352 for gripper commands.
- URSim loads the same URCap from `ursim/urcaps/`, but it cannot simulate the gripper itself. Gripper messages are tested against a fake and need a hardware check.
- The students' URSim kit downloads the URCap from Robotiq and runs a stand-in gripper, so pendant programs with gripper steps load and run in simulation. The stand-in never holds anything. It is for pendant programs, not for the bridge's gripper messages.
- The kit sets URSim's payload to the gripper alone, 1.013 kg with its centre 75.5 mm from the flange (Robotiq's manual for Universal Robots, revision 2026/03/17, section 5.2.3). **To do (maintainer).** Record the payload set on the lab's arms, and how students add the weight of what the gripper holds.
- Robotiq's manual gives the 2F-140's TCP as 244 mm from the flange. The config uses 194 mm, measured from CAD. **To do (maintainer).** Confirm which the lab's arms use.

## 6. Before any supervised run

- Pendant in Local mode until the run starts.
- Simulation evidence from the group, and a spoken explanation of what the arm will do.
- Reduced speed for the first run, from lower caps in the config or the robot's reduced mode limits. The pendant's speed slider does not slow the bridge's motion (in URSim), so it is not a speed control here. Keep it at 100%.
- Someone at the pendant with the emergency stop within reach.

## 7. The bridge on each arm's laptop

- Install UR Robot Bridge from the DMG on the [releases page](https://github.com/DigitalFuturesOCADU/ur-robot-bridge/releases/latest). It is signed and notarized, so it opens without a warning.
- Copy the arm's config to `~/Library/Application Support/ur-robot-bridge/arm.toml` (on Windows, `%APPDATA%\ur-robot-bridge\arm.toml`). Start from `config/arm-a.example.toml`, set `name`, `host` to the arm's IP, `target = "robot"`, and the box and TCP measured for that arm. Students do not edit it.
- Open the app. The window shows the arm's name, not "Fake robot". The first time, macOS asks whether the app may use the local network. Allow it, or it cannot reach the arm. If it was refused, turn it on in System Settings, Privacy and Security, Local Network.
- The app writes `bridge.log` in the same folder. Look there when it will not start.
- Without `arm.toml`, the app runs the fake robot. That is how students use it on their own laptops.

## 8. Still to test on the arms

- Whether Local mode blocks `ur_rtde` control.
- Jogging on the pendant with the bridge connected. In URSim it ends the bridge's control script, the bridge stops and says so, and the window's Resume takes control back.
- The speed slider. In URSim it does not slow `servoL` or `servoJ`.
- Whether the pendants show RX RY RZ in radians or degrees, and that Feature is set to Base on the Move screen.
- Whether `ur_rtde` needs Remote Control mode.
- Servo settings that are smooth on a UR10e.
- Wrist 3 starting angle. Start each session with wrist 3 near 0°, so turning the tool to the config orientation cannot reach the joint limit.
- Force thresholds for push, tap, and lean.
- Freedrive from `ur_rtde`. Set the payload for the Robotiq gripper on the pendant first, or the arm can sag or drift when freedrive starts.
- The bridge's UR10e model against the arm's calibrated kinematics. The bridge refuses clips if they differ by more than 1 cm at the TCP; expect a few millimetres.
- Clip playback on the arm at the joint speed and acceleration caps.
- Clamping risk where the arms sit close to walls or furniture, as part of the risk assessment.
- Tool tilt near the box corners. With 30° of tilt the wrist sits further out, so check the corners for joint limits and for clearance from the stand.
- The gripper through the URCap socket: Activate from the window, Open, Close, and the Close to slider.
- The gripper's speed and force at the configured caps (10 cm/s, 40 N). The bridge maps them linearly onto Robotiq's registers, which may not match the 2F-140 exactly.
- The hold on stop. Close slowly, press Stop partway, and check the fingers stop. Then close on a soft object, press Stop, and check the grip stays.
- Pinch points between the 2F-140 fingers, as part of the risk assessment.

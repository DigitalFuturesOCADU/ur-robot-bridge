URSim kit for UR Robot Bridge

Starts URSim, Universal Robots' simulator, in Docker, and sets it up so
UR Robot Bridge can drive it and so pendant programs can use the gripper.
You need Docker Desktop and nothing else. The full guide, with pictures,
is on the UR Robot Bridge site, on the Simulator page.

macOS: open Terminal in this folder, then

    bash ursim.sh up        start URSim and point the app at it
    bash ursim.sh down      stop it, and put the app back on the fake robot

Windows: open PowerShell in this folder, then

    .\ursim up
    .\ursim down

Also: home (tool back to the middle of the box, with the app closed),
unstop (clear a protective stop), status, and logs.

The first time, the pendant opens in your browser and asks you to confirm
the safety configuration. Press Confirm Safety Configuration once. The
kit never confirms it for you, and it changes no safety setting.

The gripper

The first time, the kit also downloads the Robotiq gripper's URCap, the
gripper's pendant software, from Robotiq. It is 28 MB. It is Robotiq's
software under Robotiq's licence, which does not let anyone else hand it
out, so it is not in this kit. If the download fails, URSim starts
without the gripper and the terminal says how to fetch the file yourself:
put UCG-3.48.0.zip in Documents/ur-robot-bridge/ursim/urcaps, then run
down and up.

URSim has no gripper of its own, so the kit runs a stand-in that answers
the URCap as a Robotiq 2F gripper would. A pendant program with gripper
steps then loads and runs. Activate the gripper on the pendant each time
URSim starts: Installation > URCaps > Gripper > Activate. The stand-in
opens, closes and goes to a position. It never holds anything, the force
setting does nothing, and no fingers show in URSim's picture. The app's
Gripper card stays off in URSim.

What the kit sets in URSim's installation

  TCP        z 194 mm, the centre of the open fingertips, from arm.toml
  Payload    1.013 kg, centre of mass 75.5 mm from the flange along z.
             The 2F-140 with its coupling, from Robotiq's "2F-85 & 2F-140
             Instruction Manual for Universal Robots", revision 2026/03/17,
             section 5.2.3. Set only while the payload is still empty.
  Tool I/O   controlled by Robotiq_Grippers, as on an arm with the gripper

Pendant programs

Programs saved on URSim's pendant are in
Documents/ur-robot-bridge/ursim/programs, as name.urp, with name.txt and
name.script beside it. To take one to the arm, copy the .urp to a FAT32
USB drive. Leave default.installation behind: it is URSim's, with factory
safety settings. The Simulator page lists what to compare on the arm's
pendant before a supervised run.

Files:
  ursim.sh          the macOS script
  ursim.ps1         the Windows script, run through ursim.cmd
  ursim_helper.py   runs inside the URSim container, with URSim's own Python
  ursim_gripper.py  the stand-in gripper, also inside the container
  arm.toml          the app's settings for URSim, copied in while URSim runs

URSim's own files go in Documents/ur-robot-bridge/ursim. URSim is
Universal Robots' software, downloaded from Docker Hub under their terms.

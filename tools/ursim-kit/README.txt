URSim kit for UR Robot Bridge

Starts URSim, Universal Robots' simulator, in Docker, and sets it up so
UR Robot Bridge can drive it. You need Docker Desktop and nothing else.
The full guide, with pictures, is on the UR Robot Bridge site, on the
Simulator page.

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
kit never confirms it for you.

Files:
  ursim.sh          the macOS script
  ursim.ps1         the Windows script, run through ursim.cmd
  ursim_helper.py   runs inside the URSim container, with URSim's own Python
  arm.toml          the app's settings for URSim, copied in while URSim runs

URSim's own files go in Documents/ur-robot-bridge/ursim. URSim is
Universal Robots' software, downloaded from Docker Hub under their terms.

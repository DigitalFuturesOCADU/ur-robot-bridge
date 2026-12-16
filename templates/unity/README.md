# Unity starter

Unity scripts connected to UR Robot Bridge, ready for your own motion. For Unity 2022.3 LTS or Unity 6, in the Editor or a desktop build.

1. Open UR Robot Bridge. Away from the lab it runs a fake robot.
2. Copy everything in this folder into your Unity project's folder, so `Assets/UrBridge` lands in the project's `Assets` folder and `AGENTS.md` and `CLAUDE.md` sit next to it.
3. Make an empty GameObject where the robot's base is, and add **UrBridgeStarter** to it. It adds **UrBridgeClient** too. For a first try, leave it at the origin with no rotation.
4. Press Play. The panel in the top left of the Game view says whether the bridge is connected.
5. Tick **Drive**. The arm goes slowly to a circle in the middle of the box and follows it. The teal sphere is the tool, and the Scene view shows the box and the target.

Space or **Stop** sends `/stop` and turns Drive off.

Change `NextTarget()` in `UrBridgeStarter.cs` to make your own motion. It returns a point in centimetres in the robot's base frame, or `null` to pause.

The GameObject with the starter stands at the robot's base. Its red X arrow points along the robot's +x, its blue Z arrow along the robot's +y (away from the table), and its green Y arrow up. `UrBridgeClient.ToRobotCm()` turns a Unity position into robot centimetres, so to follow an object, return `UrBridgeClient.ToRobotCm(transform, someObject.position)`.

`AGENTS.md` tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the project folder, next to `Assets`.

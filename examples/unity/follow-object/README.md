# Follow an object (Unity)

The robot's tool follows a GameObject in your Unity scene. Move the object, in Play mode, and the arm goes with it, inside the box the bridge allows.

Works in Unity 2022.3 LTS and Unity 6, in the Editor and in desktop builds. It does not work in WebGL builds.

## Set up

1. Open UR Robot Bridge. On a laptop without an arm it runs a fake robot.
2. Copy the `Assets/UrBridge` folder into your project's `Assets` folder.
3. Make an empty GameObject named `RobotBase` where the robot's base is in your scene. See "Which way the robot base faces" below. For a first try, leave it at the origin with no rotation.
4. Add **UrBridgeClient** and **FollowTransform** to any GameObject. Drag that GameObject into FollowTransform's **Bridge** slot, `RobotBase` into **Robot Base**, and the object to follow into **Target**.
5. Put the target inside the box. With `RobotBase` at the origin, the usual lab box is x from -0.4 to 0.4, y (up) from 0.15 to 0.65, and z from -0.9 to -0.4, in Unity metres. The Scene view shows the box as a wire box, green once the bridge has sent the real one.
6. Press Play. The panel in the top left of the Game view says whether the bridge is connected.
7. Tick **Drive**, then move the target slowly. The teal sphere shows where the tool is, from the bridge's `/state` messages.

Space or **Stop** sends `/stop` and turns Drive off. To carry on after a Stop, clear it in the bridge's window.

## Which way the robot base faces

Unity is left-handed with Y up, in metres. The robot's base frame is right-handed with Z up, in centimetres. The scripts swap Unity's Y and Z and multiply by 100, which turns one into the other.

So set `RobotBase` up like this, using its arrows in the Scene view (with the tool handle set to Local):

- The red X arrow points along the robot's +x.
- The blue Z arrow points along the robot's +y. The table is at negative y, so the blue arrow points away from the table.
- The green Y arrow points up.

Standing at the table and facing the robot, you look along the blue arrow, and the red arrow points to your right. Check this in the bridge's 3D view before using it on an arm: move the target along the red arrow and the tool should move along +x.

The scale of `RobotBase` is ignored.

## Things to know

- **Move the target slowly.** FollowTransform sends at most 30 targets a second. The bridge refuses a jump of more than 5 cm between two targets, which is 1.5 m/s at that rate. Dragging the object fast in the Scene view can do that. The bridge also caps the speed, so a fast target makes the arm lag behind.
- **A far target starts a slow approach.** If the target is far from the tool when you tick Drive, the arm moves to it slowly first, then follows.
- **Stopping sending pauses the arm.** Untick Drive, or stop Play mode, and the bridge pauses the arm a quarter of a second later.
- **Points outside the box are held at its nearest face.**
- `UrBridgeClient` has `Send(address, args...)` for any other message on the [Messages page](https://digitalfuturesocadu.github.io/ur-robot-bridge/messages.html), and a `StatusReceived` event to wait for `Arrived` after a `/move`.

## How it works

- `UrBridgeClient.cs` connects to `ws://localhost:8765/ws` with `ClientWebSocket` on a background thread, and tries again every second. Messages it receives wait in a queue and are read in `Update()`, on Unity's main thread, so its properties are safe to use anywhere.
- It writes and reads the JSON by hand. `JsonUtility` cannot read lists that mix numbers and text, and numbers are always written with a dot, whatever the computer's language settings.
- `FollowTransform.cs` converts the target's position with `UrBridgeClient.ToRobotCm()`, sends it as `/target`, and places the sphere with `UrBridgeClient.ToUnity()`.

If Unity never connects, try `ws://127.0.0.1:8765/ws` in UrBridgeClient's **Url**.

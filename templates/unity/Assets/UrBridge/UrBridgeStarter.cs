// UR Robot Bridge starter for Unity.
//
// Change NextTarget() to make your own motion. Everything else sends it to the
// bridge, shows what the robot is doing, and gives you a Stop.
//
// Put this and UrBridgeClient on one empty GameObject that stands where the
// robot's base is: red X arrow along the robot's +x, blue Z arrow along the
// robot's +y (away from the table), green Y arrow up. Unity metres become
// centimetres in the robot's base frame through UrBridgeClient.ToRobotCm().

using UnityEngine;
#if ENABLE_INPUT_SYSTEM
using UnityEngine.InputSystem;
#endif

[RequireComponent(typeof(UrBridgeClient))]
public class UrBridgeStarter : MonoBehaviour
{
    [Tooltip("Targets are sent only while this is on")]
    public bool drive = false;

    const float SendInterval = 1f / 30f;   // at most 30 targets a second
    UrBridgeClient bridge;
    Vector3? lastTarget;
    float lastSent = -1f;
    Transform toolSphere;

    // Your motion goes here. Return a point in cm in the robot's base frame,
    // or null to send nothing, and the arm pauses a quarter of a second later.
    //
    // This one goes round a circle 20 cm across in the middle of the box, at
    // about 5 cm/s. To follow an object in the scene instead, return
    //     UrBridgeClient.ToRobotCm(transform, someObject.position);
    Vector3? NextTarget()
    {
        Vector3 center = (bridge.BoxMinCm + bridge.BoxMaxCm) / 2f;
        float angle = Time.time * 0.5f;   // radians
        return center + new Vector3(Mathf.Cos(angle), Mathf.Sin(angle), 0f) * 10f;
    }

    void Start()
    {
        bridge = GetComponent<UrBridgeClient>();

        // A sphere without a collider, to show where the tool is.
        var sphere = GameObject.CreatePrimitive(PrimitiveType.Sphere);
        sphere.name = "Tool (from the bridge)";
        Destroy(sphere.GetComponent<Collider>());
        sphere.GetComponent<Renderer>().material.color = new Color(0.12f, 0.44f, 0.42f);
        sphere.transform.localScale = Vector3.one * 0.04f;
        toolSphere = sphere.transform;
        toolSphere.gameObject.SetActive(false);
    }

    void Update()
    {
        if (StopKeyPressed()) Stop();

        lastTarget = drive ? NextTarget() : null;
        if (lastTarget.HasValue && bridge.Connected && Time.unscaledTime - lastSent >= SendInterval - 0.002f)
        {
            lastSent = Time.unscaledTime;
            bridge.SendTarget(lastTarget.Value);
        }

        toolSphere.gameObject.SetActive(bridge.HasState);
        if (bridge.HasState) toolSphere.position = UrBridgeClient.ToUnity(transform, bridge.ToolCm);
    }

    public void Stop()
    {
        drive = false;
        bridge.SendStop();
    }

    bool StopKeyPressed()
    {
#if ENABLE_INPUT_SYSTEM
        return Keyboard.current != null && Keyboard.current.spaceKey.wasPressedThisFrame;
#else
        return Input.GetKeyDown(KeyCode.Space);
#endif
    }

    // A small panel in the Game view, with Drive, Stop and what the robot is doing.
    void OnGUI()
    {
        GUILayout.BeginArea(new Rect(10, 10, 460, 140), GUI.skin.box);
        GUILayout.Label(bridge.Connected ? "Connected to the bridge" : "Not connected. Is UR Robot Bridge open?");
        if (bridge.HasState)
        {
            Vector3 p = bridge.ToolCm;
            GUILayout.Label($"Mode: {bridge.Mode}{(bridge.Busy ? " (busy)" : "")}   Tool at {p.x:F1}, {p.y:F1}, {p.z:F1} cm");
        }
        GUILayout.BeginHorizontal();
        drive = GUILayout.Toggle(drive, " Drive");
        if (GUILayout.Button("Stop (space)", GUILayout.Width(120))) Stop();
        GUILayout.EndHorizontal();
        GUILayout.Label(bridge.Status);
        GUILayout.EndArea();
    }

    // The working area as a wire box, and the target as a small ring, in the Scene view.
    void OnDrawGizmos()
    {
        var client = GetComponent<UrBridgeClient>();
        if (client == null) return;
        Vector3 min = client.BoxMinCm, max = client.BoxMaxCm;
        Vector3 center = new Vector3(min.x + max.x, min.z + max.z, min.y + max.y) / 200f;   // swap y and z, cm to m
        Vector3 size = new Vector3(max.x - min.x, max.z - min.z, max.y - min.y) / 100f;
        Gizmos.matrix = Matrix4x4.TRS(transform.position, transform.rotation, Vector3.one);
        Gizmos.color = client.HasWorkspace ? new Color(0.2f, 0.7f, 0.3f) : Color.gray;
        Gizmos.DrawWireCube(center, size);
        if (lastTarget.HasValue)
        {
            Gizmos.matrix = Matrix4x4.identity;
            Gizmos.color = new Color(0.8f, 0.3f, 0.1f);
            Gizmos.DrawWireSphere(UrBridgeClient.ToUnity(transform, lastTarget.Value), 0.03f);
        }
    }
}

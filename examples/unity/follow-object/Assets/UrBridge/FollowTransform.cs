// Follow an object: the robot's tool follows a GameObject in your scene.
//
// While Drive is on, this sends the target's position as /target, at most 30
// times a second, measured from robotBase and converted to centimetres in the
// robot's base frame. Space or the Stop button sends /stop and turns Drive off.
// A sphere shows where the tool is, from the /state messages the bridge sends
// back, and the working area is drawn as a wire box in the Scene view.

using UnityEngine;
#if ENABLE_INPUT_SYSTEM
using UnityEngine.InputSystem;
#endif

public class FollowTransform : MonoBehaviour
{
    [Tooltip("The UrBridgeClient in the scene")]
    public UrBridgeClient bridge;

    [Tooltip("Stands where the robot's base is. Blue Z arrow along the robot's +y, away from the table")]
    public Transform robotBase;

    [Tooltip("The object the tool follows")]
    public Transform target;

    [Tooltip("Targets are sent only while this is on")]
    public bool drive = false;

    [Tooltip("Size of the sphere that shows the tool, in metres")]
    public float toolSphereSize = 0.04f;

    const float SendInterval = 1f / 30f;   // at most 30 targets a second
    float lastSent = -1f;
    Transform toolSphere;

    void Start()
    {
        if (bridge == null || robotBase == null || target == null)
        {
            Debug.LogError("FollowTransform needs Bridge, Robot Base and Target set in the Inspector");
            enabled = false;
            return;
        }

        // A sphere without a collider, to show where the tool is.
        var sphere = GameObject.CreatePrimitive(PrimitiveType.Sphere);
        sphere.name = "Tool (from the bridge)";
        Destroy(sphere.GetComponent<Collider>());
        sphere.GetComponent<Renderer>().material.color = new Color(0.12f, 0.44f, 0.42f);
        sphere.transform.localScale = Vector3.one * toolSphereSize;
        toolSphere = sphere.transform;
        toolSphere.gameObject.SetActive(false);
    }

    void Update()
    {
        if (StopKeyPressed()) Stop();

        // Send the target, if Drive is on and enough time has passed.
        if (drive && bridge.Connected && Time.unscaledTime - lastSent >= SendInterval - 0.002f)
        {
            lastSent = Time.unscaledTime;
            Vector3 cm = UrBridgeClient.ToRobotCm(robotBase, target.position);
            bridge.SendTarget(cm);
        }

        // Show the tool where the bridge says it is.
        toolSphere.gameObject.SetActive(bridge.HasState);
        if (bridge.HasState) toolSphere.position = UrBridgeClient.ToUnity(robotBase, bridge.ToolCm);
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
        GUILayout.BeginArea(new Rect(10, 10, 460, 160), GUI.skin.box);
        GUILayout.Label(bridge.Connected ? "Connected to the bridge" : "Not connected. Is UR Robot Bridge open?");
        if (bridge.HasState)
        {
            Vector3 p = bridge.ToolCm;
            GUILayout.Label($"Mode: {bridge.Mode}{(bridge.Busy ? " (busy)" : "")}   Tool at {p.x:F1}, {p.y:F1}, {p.z:F1} cm");
        }
        if (target != null && robotBase != null)
        {
            Vector3 t = UrBridgeClient.ToRobotCm(robotBase, target.position);
            GUILayout.Label($"Target at {t.x:F1}, {t.y:F1}, {t.z:F1} cm");
        }
        GUILayout.BeginHorizontal();
        drive = GUILayout.Toggle(drive, " Drive");
        if (GUILayout.Button("Stop (space)", GUILayout.Width(120))) Stop();
        GUILayout.EndHorizontal();
        GUILayout.Label(bridge.Status);
        GUILayout.EndArea();
    }

    // The working area, as a wire box in the Scene view. It turns green once
    // the bridge has sent the real one.
    void OnDrawGizmos()
    {
        if (robotBase == null || bridge == null) return;
        Vector3 min = bridge.BoxMinCm, max = bridge.BoxMaxCm;
        Vector3 center = new Vector3(min.x + max.x, min.z + max.z, min.y + max.y) / 200f;   // swap y and z, cm to m
        Vector3 size = new Vector3(max.x - min.x, max.z - min.z, max.y - min.y) / 100f;
        Gizmos.matrix = Matrix4x4.TRS(robotBase.position, robotBase.rotation, Vector3.one);
        Gizmos.color = bridge.HasWorkspace ? new Color(0.2f, 0.7f, 0.3f) : Color.gray;
        Gizmos.DrawWireCube(center, size);
    }
}

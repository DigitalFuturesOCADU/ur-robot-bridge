// UR Robot Bridge client for Unity.
//
// Connects to the bridge over WebSocket, sends messages, and keeps the latest
// /state, /status and /workspace the bridge sends back. Put it on any
// GameObject and point your own scripts at it.
//
// Positions here are in centimetres in the robot's base frame, the same as the
// messages: x sideways, y negative toward the table, z up. ToUnity() and
// ToRobotCm() convert between that and Unity's world space.
//
// The socket runs on a background thread. Messages it receives wait in a queue
// and are read in Update(), on Unity's main thread, so the properties below are
// safe to use from any MonoBehaviour.
//
// Desktop and the Editor only. ClientWebSocket does not work in WebGL builds.

using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;

public class UrBridgeClient : MonoBehaviour
{
    [Tooltip("The bridge's WebSocket. If it never connects, try ws://127.0.0.1:8765/ws")]
    public string url = "ws://localhost:8765/ws";

    // Latest values from the bridge. Read them, do not set them.
    public bool Connected => connected;
    public bool HasState { get; private set; }
    public Vector3 ToolCm { get; private set; }          // tool position, cm, robot base frame
    public string Mode { get; private set; } = "";       // idle, move, approach, follow, paused, clip, record or stopped
    public bool Busy { get; private set; }
    public float Yaw { get; private set; }               // degrees
    public float TiltX { get; private set; }
    public float TiltY { get; private set; }
    public string Status { get; private set; } = "";     // last /status text
    public bool HasWorkspace { get; private set; }
    public Vector3 BoxMinCm { get; private set; } = new Vector3(-40, -90, 15);   // replaced by the bridge's box
    public Vector3 BoxMaxCm { get; private set; } = new Vector3(40, -40, 65);

    // Called on the main thread for every /status, for example to wait for "Arrived".
    public event Action<string> StatusReceived;

    volatile bool connected;
    readonly ConcurrentQueue<string> inbox = new ConcurrentQueue<string>();
    readonly ConcurrentQueue<string> outbox = new ConcurrentQueue<string>();
    readonly SemaphoreSlim outboxSignal = new SemaphoreSlim(0);
    CancellationTokenSource quit;

    void OnEnable()
    {
        quit = new CancellationTokenSource();
        var token = quit.Token;
        Task.Run(() => RunAsync(token));   // the connection lives on a background thread
    }

    void OnDisable()
    {
        quit?.Cancel();   // drops the connection. The bridge pauses the arm when targets stop.
        connected = false;
    }

    void Update()
    {
        // Hand received messages to the main thread.
        while (inbox.TryDequeue(out string text))
        {
            if (TryParseMessage(text, out string address, out List<object> args))
                Apply(address, args);
        }
    }

    // ---- Sending ----

    // Send one message, for example Send("/move", 10f, -65f, 40f) or Send("/stop").
    // Numbers are in cm and degrees. Returns false, and drops the message, when
    // not connected, so old targets are never sent late.
    public bool Send(string address, params object[] args)
    {
        if (!connected) return false;
        var json = new StringBuilder();
        json.Append("{\"address\":");
        AppendString(json, address);
        json.Append(",\"args\":[");
        for (int i = 0; i < args.Length; i++)
        {
            if (i > 0) json.Append(',');
            if (!AppendValue(json, args[i]))
            {
                Debug.LogWarning($"UR Bridge: not sending {address}, argument {i} is not a finite number or text");
                return false;
            }
        }
        json.Append("]}");
        outbox.Enqueue(json.ToString());
        outboxSignal.Release();
        return true;
    }

    public bool SendTarget(Vector3 cm) => Send("/target", cm.x, cm.y, cm.z);
    public bool SendMove(Vector3 cm) => Send("/move", cm.x, cm.y, cm.z);
    public bool SendStop() => Send("/stop");

    // ---- Frames ----
    //
    // Unity is left-handed with Y up, in metres. The robot's base frame is
    // right-handed with Z up, in centimetres. Swapping Y and Z converts one to
    // the other. robotBase stands where the robot's base is: its red X arrow
    // along the robot's +x, its blue Z arrow along the robot's +y (away from
    // the table), and its green Y arrow up. Its scale is ignored.

    public static Vector3 ToRobotCm(Transform robotBase, Vector3 worldPosition)
    {
        Vector3 local = Quaternion.Inverse(robotBase.rotation) * (worldPosition - robotBase.position);
        return new Vector3(local.x, local.z, local.y) * 100f;
    }

    public static Vector3 ToUnity(Transform robotBase, Vector3 cm)
    {
        Vector3 local = new Vector3(cm.x, cm.z, cm.y) / 100f;
        return robotBase.position + robotBase.rotation * local;
    }

    // ---- Receiving ----

    void Apply(string address, List<object> args)
    {
        if (address == "/state" && args.Count >= 5)
        {
            ToolCm = new Vector3(Num(args[0]), Num(args[1]), Num(args[2]));
            Mode = args[3] as string ?? "";
            Busy = Num(args[4]) != 0f;
            if (args.Count >= 8)
            {
                Yaw = Num(args[5]);
                TiltX = Num(args[6]);
                TiltY = Num(args[7]);
            }
            HasState = true;
        }
        else if (address == "/status" && args.Count >= 1)
        {
            Status = args[0] as string ?? "";
            StatusReceived?.Invoke(Status);
        }
        else if (address == "/workspace" && args.Count >= 6)
        {
            BoxMinCm = new Vector3(Num(args[0]), Num(args[1]), Num(args[2]));
            BoxMaxCm = new Vector3(Num(args[3]), Num(args[4]), Num(args[5]));
            HasWorkspace = true;
        }
    }

    static float Num(object v) => v is double d ? (float)d : 0f;

    // ---- The connection, on a background thread. No Unity calls in here. ----

    async Task RunAsync(CancellationToken token)
    {
        while (!token.IsCancellationRequested)
        {
            using (var socket = new ClientWebSocket())
            using (var session = CancellationTokenSource.CreateLinkedTokenSource(token))
            {
                Task receiving = null, sending = null;
                try
                {
                    await socket.ConnectAsync(new Uri(url), token);
                    while (outbox.TryDequeue(out _)) { }   // drop anything left from before
                    connected = true;
                    receiving = ReceiveLoop(socket, session.Token);
                    sending = SendLoop(socket, session.Token);
                    await Task.WhenAny(receiving, sending);   // either one ends when the connection does
                }
                catch (Exception)
                {
                    // The bridge is not open yet, or the connection closed. Try again below.
                }
                connected = false;
                session.Cancel();   // end both loops before the next connection starts
                await Quietly(receiving);
                await Quietly(sending);
            }
            try { await Task.Delay(1000, token); }   // try again every second
            catch (OperationCanceledException) { }
        }
    }

    static async Task Quietly(Task task)
    {
        if (task == null) return;
        try { await task; }
        catch (Exception) { }
    }

    async Task ReceiveLoop(ClientWebSocket socket, CancellationToken token)
    {
        var buffer = new byte[8192];
        var message = new MemoryStream();
        while (socket.State == WebSocketState.Open && !token.IsCancellationRequested)
        {
            WebSocketReceiveResult result = await socket.ReceiveAsync(new ArraySegment<byte>(buffer), token);
            if (result.MessageType == WebSocketMessageType.Close) return;
            message.Write(buffer, 0, result.Count);
            if (result.EndOfMessage)
            {
                if (result.MessageType == WebSocketMessageType.Text)
                    inbox.Enqueue(Encoding.UTF8.GetString(message.GetBuffer(), 0, (int)message.Length));
                message.SetLength(0);
            }
        }
    }

    async Task SendLoop(ClientWebSocket socket, CancellationToken token)
    {
        // One send at a time: ClientWebSocket does not allow two at once.
        while (socket.State == WebSocketState.Open && !token.IsCancellationRequested)
        {
            await outboxSignal.WaitAsync(token);
            while (outbox.TryDequeue(out string json))
            {
                byte[] bytes = Encoding.UTF8.GetBytes(json);
                await socket.SendAsync(new ArraySegment<byte>(bytes), WebSocketMessageType.Text, true, token);
            }
        }
    }

    // ---- A very small JSON writer and reader, just for bridge messages ----
    // JsonUtility cannot read lists that mix numbers and text, and numbers are
    // always written with a dot, whatever the computer's language settings.

    static bool AppendValue(StringBuilder json, object v)
    {
        switch (v)
        {
            case string s: AppendString(json, s); return true;
            case bool b: json.Append(b ? "true" : "false"); return true;
            case int n: json.Append(n.ToString(CultureInfo.InvariantCulture)); return true;
            case float f: return AppendNumber(json, f);
            case double d: return AppendNumber(json, d);
            default: return false;
        }
    }

    static bool AppendNumber(StringBuilder json, double d)
    {
        if (double.IsNaN(d) || double.IsInfinity(d)) return false;
        json.Append(d.ToString("0.####", CultureInfo.InvariantCulture));
        return true;
    }

    static void AppendString(StringBuilder json, string s)
    {
        json.Append('"');
        foreach (char c in s)
        {
            if (c == '"') json.Append("\\\"");
            else if (c == '\\') json.Append("\\\\");
            else if (c < ' ') json.Append("\\u").Append(((int)c).ToString("x4"));
            else json.Append(c);
        }
        json.Append('"');
    }

    // Reads {"address": "...", "args": [...]}. Numbers come back as double,
    // text as string, true and false as bool. Returns false for anything else.
    public static bool TryParseMessage(string json, out string address, out List<object> args)
    {
        address = null;
        args = new List<object>();
        int i = 0;
        try
        {
            SkipSpace(json, ref i);
            Expect(json, ref i, '{');
            SkipSpace(json, ref i);
            while (json[i] != '}')
            {
                string key = ReadString(json, ref i);
                SkipSpace(json, ref i);
                Expect(json, ref i, ':');
                SkipSpace(json, ref i);
                object value = ReadValue(json, ref i);
                if (key == "address") address = value as string;
                else if (key == "args" && value is List<object> list) args = list;
                SkipSpace(json, ref i);
                if (json[i] == ',') { i++; SkipSpace(json, ref i); }
            }
            return address != null;
        }
        catch (Exception)
        {
            return false;   // not a message we understand
        }
    }

    static object ReadValue(string s, ref int i)
    {
        char c = s[i];
        if (c == '"') return ReadString(s, ref i);
        if (c == '[')
        {
            var list = new List<object>();
            i++;
            SkipSpace(s, ref i);
            while (s[i] != ']')
            {
                list.Add(ReadValue(s, ref i));
                SkipSpace(s, ref i);
                if (s[i] == ',') { i++; SkipSpace(s, ref i); }
            }
            i++;
            return list;
        }
        if (string.CompareOrdinal(s, i, "true", 0, 4) == 0) { i += 4; return true; }
        if (string.CompareOrdinal(s, i, "false", 0, 5) == 0) { i += 5; return false; }
        if (string.CompareOrdinal(s, i, "null", 0, 4) == 0) { i += 4; return null; }
        int start = i;
        while (i < s.Length && "+-0123456789.eE".IndexOf(s[i]) >= 0) i++;
        if (i == start) throw new FormatException("unexpected character");
        return double.Parse(s.Substring(start, i - start), NumberStyles.Float, CultureInfo.InvariantCulture);
    }

    static string ReadString(string s, ref int i)
    {
        Expect(s, ref i, '"');
        var text = new StringBuilder();
        while (s[i] != '"')
        {
            char c = s[i++];
            if (c != '\\') { text.Append(c); continue; }
            char e = s[i++];
            switch (e)
            {
                case 'n': text.Append('\n'); break;
                case 't': text.Append('\t'); break;
                case 'r': text.Append('\r'); break;
                case 'b': text.Append('\b'); break;
                case 'f': text.Append('\f'); break;
                case 'u':
                    text.Append((char)int.Parse(s.Substring(i, 4), NumberStyles.HexNumber, CultureInfo.InvariantCulture));
                    i += 4;
                    break;
                default: text.Append(e); break;   // \" \\ \/
            }
        }
        i++;
        return text.ToString();
    }

    static void SkipSpace(string s, ref int i)
    {
        while (char.IsWhiteSpace(s[i])) i++;
    }

    static void Expect(string s, ref int i, char c)
    {
        if (s[i] != c) throw new FormatException($"expected {c}");
        i++;
    }
}

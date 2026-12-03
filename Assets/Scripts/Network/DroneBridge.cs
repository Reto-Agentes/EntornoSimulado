using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;

/// <summary>
/// Cliente WebSocket hacia el servidor de Python (agentpy + YOLO).
/// Envía: hello, telemetry, capture (+ JPG binario), eventos de inspección y de ruta.
/// Recibe: set_route, inspect, resume, stop, config.
/// Si no hay servidor, la escena sigue funcionando con las rutas de prueba de SearchArea
/// y reintenta conectarse cada pocos segundos.
/// </summary>
public class DroneBridge : MonoBehaviour
{
    public enum ProtocoloRed
    {
        /// <summary>Orquestador de Control-Central: solo se envían frames (FrameMessage); se reciben ASIGNAR_RUTA y ACTUALIZACION_MISION.</summary>
        ControlCentral,
        /// <summary>Protocolo original de Unity: hello, telemetry, capture + JPG binario y eventos.</summary>
        Original,
    }

    public string url = "ws://127.0.0.1:8766";
    [Tooltip("ControlCentral: orquestador de AgentPy (puerto 8766). Original: protocolo anterior de Unity.")]
    public ProtocoloRed protocolo = ProtocoloRed.ControlCentral;
    public bool connectOnStart = true;
    public float reconnectSeconds = 3f;
    [Tooltip("Mensajes de telemetría por segundo y por dron.")]
    public float telemetryHz = 2f;
    public bool logMessages = true;

    [Header("Control-Central (AgentPy)")]
    [Tooltip("HOVER_OBJETIVO: activado = bajar a confirmar con la altura de InspectionSettings; " +
             "desactivado = inspeccionar a la altura que manda AgentPy (target.y). En ambos casos después retoma la ruta.")]
    public bool hoverBajaAConfirmar = true;

    /// <summary>Personas encontradas según el último ACTUALIZACION_MISION (x, z).</summary>
    public IReadOnlyList<Vector2> ObjetivosEncontrados => objetivos;

    public bool Connected => ws != null && ws.State == WebSocketState.Open;
    bool Original => protocolo == ProtocoloRed.Original;

    readonly ConcurrentQueue<string> inbox = new();
    readonly ConcurrentQueue<(bool binary, byte[] data)> outbox = new();
    readonly SemaphoreSlim outboxSignal = new(0);
    readonly Dictionary<string, DroneController> drones = new();
    readonly List<Vector2> objetivos = new();

    ClientWebSocket ws;
    CancellationTokenSource cts;
    volatile bool justConnected;
    float telemetryTimer;

    void Start()
    {
        foreach (var d in FindObjectsByType<DroneController>(FindObjectsSortMode.None).OrderBy(d => d.name))
        {
            drones[d.name] = d;
            d.Cam.Captured += OnCaptured;
            d.InspectionStarted += (dc, req, res) => SendInspectEvent("inspect_started", dc, req, res, null);
            d.InspectionFinished += (dc, req, res) => SendInspectEvent("inspect_done", dc, req, res, null);
            d.RouteFinished += dc => { if (Original) SendJson(new DroneEventMessage { type = "route_done", drone = dc.name }); };
        }
        if (connectOnStart) Connect();
    }

    public void Connect()
    {
        cts?.Cancel();
        cts = new CancellationTokenSource();
        _ = ConnectionLoop(cts.Token);
        _ = SendLoop(cts.Token);
    }

    void OnDestroy()
    {
        cts?.Cancel();
        try { ws?.Abort(); } catch { }
        ws?.Dispose();
    }

    // ---------------- hilos de red ----------------

    async Task ConnectionLoop(CancellationToken ct)
    {
        var buffer = new byte[64 * 1024];
        while (!ct.IsCancellationRequested)
        {
            ws?.Dispose();
            ws = new ClientWebSocket();
            try
            {
                await ws.ConnectAsync(new Uri(url), ct);
                justConnected = true;
                var msg = new List<byte>();
                while (ws.State == WebSocketState.Open && !ct.IsCancellationRequested)
                {
                    WebSocketReceiveResult r = await ws.ReceiveAsync(new ArraySegment<byte>(buffer), ct);
                    if (r.MessageType == WebSocketMessageType.Close) break;
                    msg.AddRange(new ArraySegment<byte>(buffer, 0, r.Count));
                    if (!r.EndOfMessage) continue;
                    if (r.MessageType == WebSocketMessageType.Text) inbox.Enqueue(Encoding.UTF8.GetString(msg.ToArray()));
                    msg.Clear();
                }
            }
            catch (OperationCanceledException) { return; }
            catch (Exception) { /* servidor no disponible: reintentar */ }

            if (ct.IsCancellationRequested) return;
            try { await Task.Delay(TimeSpan.FromSeconds(reconnectSeconds), ct); } catch { return; }
        }
    }

    async Task SendLoop(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            try { await outboxSignal.WaitAsync(ct); } catch { return; }
            if (!outbox.TryDequeue(out var item)) continue;
            if (!Connected) continue; // se descarta lo que no se pudo mandar
            try
            {
                var type = item.binary ? WebSocketMessageType.Binary : WebSocketMessageType.Text;
                await ws.SendAsync(new ArraySegment<byte>(item.data), type, true, ct);
            }
            catch (OperationCanceledException) { return; }
            catch (Exception e) { Debug.LogWarning("DroneBridge: error al enviar: " + e.Message); }
        }
    }

    // ---------------- hilo principal ----------------

    void Update()
    {
        if (justConnected)
        {
            justConnected = false;
            Debug.Log($"DroneBridge: conectado a {url}");
            if (Original) SendHello();
        }

        while (inbox.TryDequeue(out string json)) Handle(json);

        // El orquestador de Control-Central trata todo mensaje como frame: la telemetría solo va en el protocolo original
        if (Original && Connected && telemetryHz > 0f)
        {
            telemetryTimer += Time.deltaTime;
            if (telemetryTimer >= 1f / telemetryHz)
            {
                telemetryTimer = 0f;
                foreach (var d in drones.Values) SendTelemetry(d);
            }
        }
    }

    void SendJson(object msg)
    {
        if (!Connected) return;
        outbox.Enqueue((false, Encoding.UTF8.GetBytes(JsonUtility.ToJson(msg))));
        outboxSignal.Release();
    }

    void SendBinary(byte[] data)
    {
        if (!Connected) return;
        outbox.Enqueue((true, data));
        outboxSignal.Release();
    }

    void SendHello()
    {
        var hello = new HelloMessage();
        var area = FindFirstObjectByType<SearchArea>();
        if (area) { hello.x_min = area.min.x; hello.z_min = area.min.y; hello.x_max = area.max.x; hello.z_max = area.max.y; }
        DroneController first = drones.Values.FirstOrDefault();
        if (first)
        {
            hello.resolution = first.Cam.resolution;
            hello.fov = first.Cam.defaultFov;
            hello.overlap = first.Cam.overlap;
        }
        var s = InspectionSettings.Instance;
        hello.descend_enabled = s && s.enableDescend;
        hello.oblique_enabled = s && s.enableOblique;
        foreach (var d in drones.Values)
            hello.drones.Add(new DroneInfo { name = d.name, pos = d.transform.position, altitude = d.Mover.altitude, speed = d.Mover.speed });
        SendJson(hello);
    }

    void SendTelemetry(DroneController d)
    {
        Vector3 p = d.transform.position;
        SendJson(new TelemetryMessage
        {
            drone = d.name,
            state = d.State.ToString(),
            time = Time.time,
            pos = p,
            agl = p.y - DroneMover.GroundHeight(p.x, p.z),
            yaw = d.transform.eulerAngles.y,
            wp = d.Mover.CurrentIndex,
            wp_count = d.Mover.waypoints.Count,
            inspect_id = d.Inspection?.id,
        });
    }

    void OnCaptured(DroneCapture cap, CaptureInfo info)
    {
        if (!Connected) return;
        if (!Original)
        {
            SendJson(FrameMessage.FromCapture(cap.name, info));
            return;
        }
        var d = cap.GetComponent<DroneController>();
        SendJson(new CaptureMessage
        {
            drone = cap.name,
            seq = info.seq,
            time = info.time,
            state = d ? d.State.ToString() : "",
            inspect_id = info.inspectId,
            pos = info.dronePos,
            yaw = info.yaw,
            cam_pos = info.camPos,
            cam_forward = info.camForward,
            cam_up = info.camUp,
            cam_right = info.camRight,
            fov = info.fov,
            resolution = info.resolution,
            ground_y = info.groundY,
            footprint = info.footprint,
            gt_visible = info.gtVisible,
            gt_occluded = info.gtOccluded,
            gt_x1 = info.gtBox.xMin, gt_y1 = info.gtBox.yMin, gt_x2 = info.gtBox.xMax, gt_y2 = info.gtBox.yMax,
        });
        SendBinary(info.jpg);
    }

    void SendInspectEvent(string type, DroneController d, InspectRequest req, InspectResult res, string reason)
    {
        if (Original) SendJson(new InspectEventMessage
        {
            type = type,
            drone = d.name,
            id = req.id,
            mode = req.mode == InspectMode.Oblique ? "lado" : "bajar",
            x = req.x, z = req.z,
            altitude_requested = req.altitude,
            altitude_used = res.altitudeUsed,
            clamped = res.clamped,
            line_blocked = res.lineOfSightBlocked,
            pitch = res.pitch,
            pos = res.position,
            reason = reason,
        });
        if (logMessages && type != "inspect_rejected")
            Debug.Log($"{d.name}: {type} {req.id} modo={req.mode} altura={res.altitudeUsed:F1} m" +
                      (res.clamped ? $" (pedida {req.altitude:F1}, limitada por copas)" : "") +
                      (res.lineOfSightBlocked ? " [vista posiblemente tapada]" : ""));
    }

    // ---------------- comandos que llegan de Python ----------------

    void Handle(string json)
    {
        // Mensajes de Control-Central: traen "tipo" (ASIGNAR_RUTA, ACTUALIZACION_MISION)
        ControlCentralMessage cc = null;
        try { cc = JsonUtility.FromJson<ControlCentralMessage>(json); } catch { /* no es de Control-Central */ }
        if (cc != null && !string.IsNullOrEmpty(cc.tipo)) { HandleControlCentral(cc, json); return; }

        InboundMessage m;
        try { m = JsonUtility.FromJson<InboundMessage>(json); }
        catch (Exception e) { Debug.LogWarning($"DroneBridge: JSON inválido ({e.Message}): {json}"); return; }
        if (m == null || string.IsNullOrEmpty(m.type)) return;

        if (m.type == "config") { ApplyConfig(m); return; }

        foreach (DroneController d in Targets(m.drone))
        {
            switch (m.type)
            {
                case "set_route":
                    d.SetRoute((m.waypoints ?? new List<WaypointXZ>()).Select(w => new Vector2(w.x, w.z)), m.altitude, m.speed);
                    if (logMessages) Debug.Log($"{d.name}: ruta de {m.waypoints?.Count ?? 0} waypoints");
                    break;
                case "inspect":
                    var req = new InspectRequest
                    {
                        id = string.IsNullOrEmpty(m.id) ? Guid.NewGuid().ToString("N").Substring(0, 8) : m.id,
                        mode = m.mode == "lado" || m.mode == "oblique" ? InspectMode.Oblique : InspectMode.Descend,
                        x = m.x, z = m.z, altitude = m.altitude, fov = m.fov, pitch = m.pitch,
                        hoverSeconds = m.hover_s, captures = m.captures,
                    };
                    if (!d.TryInspect(req, out string reason))
                    {
                        SendInspectEvent("inspect_rejected", d, req, default, reason);
                        if (logMessages) Debug.Log($"{d.name}: inspección {req.id} rechazada: {reason}");
                    }
                    break;
                case "stop":
                    d.Stop();
                    break;
                case "resume":
                    d.Resume();
                    break;
                default:
                    Debug.LogWarning("DroneBridge: tipo de mensaje desconocido: " + m.type);
                    return;
            }
        }
    }

    // ---------------- comandos de Control-Central (AgentPy) ----------------

    void HandleControlCentral(ControlCentralMessage m, string json)
    {
        switch (m.tipo)
        {
            case "ASIGNAR_RUTA":
                AsignarRutas(m.drones);
                break;
            case "ACTUALIZACION_MISION":
                ActualizarObjetivos(m.objetivos_encontrados);
                EjecutarComandos(m.comandos);
                break;
            default:
                Debug.LogWarning($"DroneBridge: tipo de Control-Central desconocido: {m.tipo} ({json})");
                break;
        }
    }

    void AsignarRutas(List<RutaDron> rutas)
    {
        if (rutas == null) return;
        foreach (RutaDron r in rutas)
        {
            if (!TryGetDrone(r.drone_id, out DroneController d)) continue;
            if (r.distancia_captura > 0f) d.Cam.fixedSpacing = r.distancia_captura;
            var puntos = (r.waypoints ?? new List<WaypointXZ>()).Select(w => new Vector2(w.x, w.z));
            d.SetRoute(puntos, r.altitud, -1f);
            if (logMessages)
                Debug.Log($"{d.name}: ASIGNAR_RUTA {r.waypoints?.Count ?? 0} waypoints, altitud {r.altitud:F1} m, " +
                          $"captura cada {d.Cam.Spacing:F2} m");
        }
    }

    void ActualizarObjetivos(List<WaypointXZ> lista)
    {
        if (lista == null) return;
        objetivos.Clear();
        foreach (WaypointXZ o in lista) objetivos.Add(new Vector2(o.x, o.z));
    }

    void EjecutarComandos(List<ComandoDron> comandos)
    {
        if (comandos == null) return;
        foreach (ComandoDron c in comandos)
        {
            if (!TryGetDrone(c.drone_id, out DroneController d)) continue;
            switch (c.accion)
            {
                case "HOVER_OBJETIVO":
                    if (c.target == null) { Debug.LogWarning($"DroneBridge: HOVER_OBJETIVO sin target para {d.name}"); break; }
                    var req = new InspectRequest
                    {
                        id = Guid.NewGuid().ToString("N").Substring(0, 8),
                        mode = InspectMode.Descend,
                        x = c.target.x,
                        z = c.target.z,
                        altitude = hoverBajaAConfirmar ? -1f : c.target.y,
                    };
                    if (d.TryInspect(req, out string reason))
                    {
                        if (logMessages) Debug.Log($"{d.name}: HOVER_OBJETIVO en ({c.target.x:F1}, {c.target.z:F1})");
                    }
                    else
                    {
                        SendInspectEvent("inspect_rejected", d, req, default, reason);
                        if (logMessages) Debug.Log($"{d.name}: HOVER_OBJETIVO rechazado: {reason}");
                    }
                    break;
                default:
                    Debug.LogWarning($"DroneBridge: acción desconocida para {d.name}: {c.accion}");
                    break;
            }
        }
    }

    bool TryGetDrone(string id, out DroneController d)
    {
        if (!string.IsNullOrEmpty(id) && drones.TryGetValue(id, out d)) return true;
        d = null;
        Debug.LogWarning("DroneBridge: dron desconocido: " + id);
        return false;
    }

    IEnumerable<DroneController> Targets(string name)
    {
        if (string.IsNullOrEmpty(name) || name == "all") return drones.Values;
        if (drones.TryGetValue(name, out var d)) return new[] { d };
        Debug.LogWarning("DroneBridge: dron desconocido: " + name);
        return Array.Empty<DroneController>();
    }

    void ApplyConfig(InboundMessage m)
    {
        var s = InspectionSettings.Instance;
        if (!s) return;
        if (m.descend >= 0) s.enableDescend = m.descend == 1;
        if (m.oblique >= 0) s.enableOblique = m.oblique == 1;
        if (logMessages) Debug.Log($"DroneBridge: inspección bajar={s.enableDescend} lado={s.enableOblique}");
    }
}

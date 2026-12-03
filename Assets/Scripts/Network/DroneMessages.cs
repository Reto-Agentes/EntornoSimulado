using System;
using System.Collections.Generic;
using UnityEngine;

// Mensajes JSON entre Unity y Python (ver python/PROTOCOLO.md).
// Coordenadas en metros, sistema de Unity: X y Z en el suelo, Y hacia arriba.

[Serializable] public class WaypointXZ { public float x, z; }

/// <summary>Cualquier mensaje que llega de Python. Los campos que no vengan quedan con su valor por defecto.</summary>
[Serializable]
public class InboundMessage
{
    public string type;          // set_route | inspect | resume | stop | config
    public string drone;         // nombre del dron o "all"
    // set_route
    public List<WaypointXZ> waypoints;
    public float speed = -1f;
    // set_route / inspect
    public float altitude = -1f;
    // inspect
    public string id;
    public string mode;          // "bajar" | "lado"
    public float x, z;
    public float fov = -1f;
    public float pitch = -1f;
    public float hover_s = -1f;
    public int captures = -1;
    // config
    public int descend = -1;     // 1 = activar, 0 = desactivar, -1 = sin cambio
    public int oblique = -1;
}

[Serializable] public class DroneInfo { public string name; public Vector3 pos; public float altitude; public float speed; }

[Serializable]
public class HelloMessage
{
    public string type = "hello";
    public List<DroneInfo> drones = new();
    public float x_min, z_min, x_max, z_max;   // área de búsqueda
    public int resolution;
    public float fov;                          // FOV vertical del barrido
    public float overlap;
    public bool descend_enabled, oblique_enabled;
}

[Serializable]
public class TelemetryMessage
{
    public string type = "telemetry";
    public string drone;
    public string state;
    public float time;
    public Vector3 pos;
    public float agl;
    public float yaw;
    public int wp, wp_count;
    public string inspect_id;
}

[Serializable]
public class CaptureMessage
{
    public string type = "capture";   // le sigue un frame binario con el JPG
    public string drone;
    public int seq;
    public float time;
    public string state;
    public string inspect_id;
    public Vector3 pos;
    public float yaw;
    public Vector3 cam_pos, cam_forward, cam_up, cam_right;
    public float fov;
    public int resolution;
    public float ground_y;
    public float footprint;
    // verdad de terreno (solo evaluación / detector simulado)
    public bool gt_visible;
    public bool gt_occluded;
    public float gt_x1, gt_y1, gt_x2, gt_y2;
}

[Serializable]
public class InspectEventMessage
{
    public string type;              // inspect_started | inspect_done | inspect_rejected
    public string drone;
    public string id;
    public string mode;
    public float x, z;
    public float altitude_requested, altitude_used;
    public bool clamped;
    public bool line_blocked;
    public float pitch;
    public Vector3 pos;
    public string reason;
}

[Serializable] public class DroneEventMessage { public string type; public string drone; public string detail; }

/// <summary>
/// Frame en el formato de Control-Central (Deteccion/servicio.py, validar_mensaje_entrada):
/// un solo JSON de texto con el JPG en Base64. Campos obligatorios: frame_id, drone_id, pos, yaw, image.
/// Los campos extra (agl, pitch) los ignora el validador.
/// </summary>
[Serializable]
public class FrameMessage
{
    public int frame_id;      // consecutivo por dron; se identifica junto con drone_id
    public string drone_id;   // "dron_1", "dron_2", "dron_3" (nombre del objeto en la escena)
    public float[] pos;       // [x, y, z] del dron; y es la altura absoluta del mundo, no sobre el suelo
    public float yaw;         // grados (eulerAngles.y): 0 = +Z, crece en sentido horario visto desde arriba
    public float agl;         // altura sobre el suelo bajo el dron (el terreno no es plano)
    public float pitch;       // inclinación de la cámara bajo el horizonte (90 = vertical hacia abajo)
    public string image;      // JPG en Base64

    public static FrameMessage FromCapture(string droneId, CaptureInfo info)
    {
        Vector3 p = info.dronePos;
        return new FrameMessage
        {
            frame_id = info.seq,
            drone_id = droneId,
            pos = new[] { p.x, p.y, p.z },
            yaw = info.yaw,
            agl = p.y - info.groundY,
            pitch = Mathf.Asin(Mathf.Clamp(-info.camForward.y, -1f, 1f)) * Mathf.Rad2Deg,
            image = Convert.ToBase64String(info.jpg),
        };
    }

    public string ToJson() => JsonUtility.ToJson(this);
}

// ---------------- Mensajes de Control-Central (Agentes/orquestador.py) ----------------
// Se distinguen de los mensajes anteriores porque traen "tipo" en lugar de "type".

/// <summary>Ruta de un dron dentro de ASIGNAR_RUTA.</summary>
[Serializable]
public class RutaDron
{
    public string drone_id;                 // "dron_1"...
    public string accion;                   // "PATRULLANDO"
    public float altitud = -1f;             // m sobre el terreno
    public float distancia_captura = -1f;   // m entre capturas
    public List<WaypointXZ> waypoints;
}

[Serializable] public class PuntoXYZ { public float x, y, z; }

/// <summary>Orden para un dron dentro de ACTUALIZACION_MISION.</summary>
[Serializable]
public class ComandoDron
{
    public string drone_id;
    public string accion;                   // "HOVER_OBJETIVO"
    public PuntoXYZ target;                 // y = altitud de AgentPy (hoy 40 m)
}

/// <summary>
/// Mensaje del orquestador de AgentPy.
///   ASIGNAR_RUTA:          drones (waypoints, altitud y distancia de captura por dron)
///   ACTUALIZACION_MISION:  objetivos_encontrados + comandos
/// </summary>
[Serializable]
public class ControlCentralMessage
{
    public string tipo;
    public List<RutaDron> drones;
    public List<WaypointXZ> objetivos_encontrados;
    public List<ComandoDron> comandos;
}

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

using System;
using System.Collections.Generic;
using UnityEngine;

public enum DroneState { Idle, Route, Transit, Descend, Hover, Ascend, Stopped }

public enum InspectMode
{
    /// <summary>Bajar sobre el punto con la cámara vertical.</summary>
    Descend,
    /// <summary>Alejarse del punto y mirarlo con la cámara inclinada (ver a la persona de lado).</summary>
    Oblique,
}

public class InspectRequest
{
    public string id;
    public InspectMode mode;
    public float x, z;
    public float altitude = -1f;   // m sobre el suelo (en Oblique: sobre el suelo del punto)
    public float fov = -1f;
    public float pitch = -1f;      // solo Oblique
    public float hoverSeconds = -1f;
    public int captures = -1;
}

public struct InspectResult
{
    public float altitudeRequested;
    public float altitudeUsed;       // sobre el suelo del punto inspeccionado
    public bool clamped;             // no pudo bajar lo pedido por las copas
    public bool lineOfSightBlocked;  // estimación: una copa tapa la vista al punto (Oblique)
    public Vector3 position;
    public float pitch;
}

/// <summary>
/// Estado de un dron: sigue su ruta (DroneMover + capturas automáticas) y, cuando se le pide,
/// interrumpe la ruta para inspeccionar un punto y después la retoma donde la dejó.
///   Route → Transit (horizontal, a altura de crucero) → Descend → Hover (captura) → Ascend → Route
/// </summary>
[RequireComponent(typeof(DroneMover), typeof(DroneCapture))]
public class DroneController : MonoBehaviour
{
    [Tooltip("Velocidad vertical (m/s) al bajar y subir.")]
    public float verticalSpeed = 4f;

    public DroneState State { get; private set; } = DroneState.Idle;
    public InspectRequest Inspection { get; private set; }
    public InspectResult LastResult { get; private set; }
    public DroneMover Mover { get; private set; }
    public DroneCapture Cam { get; private set; }
    public bool IsInspecting => State is DroneState.Transit or DroneState.Descend or DroneState.Hover
                                || (State == DroneState.Ascend && Inspection != null);

    /// <summary>Llegó a la pose de inspección (antes de capturar).</summary>
    public event Action<DroneController, InspectRequest, InspectResult> InspectionStarted;
    public event Action<DroneController, InspectRequest, InspectResult> InspectionFinished;
    public event Action<DroneController> RouteFinished;

    Vector3 pose;
    Quaternion poseRotation;
    float hoverTime;
    int shotsTaken;

    void Awake()
    {
        Mover = GetComponent<DroneMover>();
        Cam = GetComponent<DroneCapture>();
    }

    public void SetRoute(IEnumerable<Vector2> points, float altitude = -1f, float speed = -1f)
    {
        if (altitude > 0f) Mover.altitude = altitude;
        if (speed > 0f) Mover.speed = speed;
        Mover.SetWaypoints(points);
        if (State == DroneState.Idle) State = DroneState.Route;
    }

    /// <summary>Intenta iniciar una inspección. Devuelve false y el motivo si no se puede.</summary>
    public bool TryInspect(InspectRequest req, out string reason)
    {
        InspectionSettings s = InspectionSettings.Instance;
        reason = null;
        if (!s) reason = "no hay InspectionSettings en la escena";
        else if (req.mode == InspectMode.Descend && !s.enableDescend) reason = "la inspeccion 'bajar' esta desactivada";
        else if (req.mode == InspectMode.Oblique && !s.enableOblique) reason = "la inspeccion 'de lado' esta desactivada";
        else if (IsInspecting) reason = "ya esta inspeccionando " + Inspection.id;
        else if (State == DroneState.Stopped) reason = "el dron esta detenido";
        if (reason != null) return false;

        bool oblique = req.mode == InspectMode.Oblique;
        if (req.altitude <= 0f) req.altitude = oblique ? s.obliqueAltitude : s.descendAltitude;
        if (req.fov <= 0f) req.fov = oblique ? s.obliqueFov : s.descendFov;
        if (req.pitch <= 0f) req.pitch = oblique ? s.obliquePitch : 90f;
        if (!oblique) req.pitch = 90f;
        req.pitch = Mathf.Clamp(req.pitch, 15f, 90f);
        if (req.hoverSeconds < 0f) req.hoverSeconds = s.hoverSeconds;
        if (req.captures < 1) req.captures = s.captures;

        ComputePose(req, s);
        Inspection = req;
        Mover.enabled = false;
        Cam.autoCapture = false;
        State = DroneState.Transit;
        return true;
    }

    void ComputePose(InspectRequest req, InspectionSettings s)
    {
        Vector2 target = new(req.x, req.z);
        float groundT = DroneMover.GroundHeight(req.x, req.z);
        Vector2 xz = target;
        float h = req.altitude;

        if (req.mode == InspectMode.Oblique)
        {
            // Acercarse desde donde viene el dron; a 'pitch' grados la cámara mira justo al punto
            Vector2 from = new(transform.position.x - req.x, transform.position.z - req.z);
            if (from.sqrMagnitude < 1f) from = -new Vector2(transform.forward.x, transform.forward.z);
            from.Normalize();
            float tan = Mathf.Tan(req.pitch * Mathf.Deg2Rad);
            for (int i = 0; i < 3; i++) // si las copas lo obligan a subir, se aleja para seguir mirando al punto
            {
                xz = target + from * (h / tan);
                h = Mathf.Max(req.altitude, TreeClearance.SafeHeight(xz, s) - groundT);
            }
            xz = target + from * (h / tan);
            Vector3 look = new(target.x - xz.x, 0f, target.y - xz.y);
            poseRotation = Quaternion.LookRotation(look, Vector3.up);
        }
        else
        {
            h = Mathf.Max(req.altitude, TreeClearance.SafeHeight(xz, s) - groundT);
            poseRotation = Quaternion.Euler(0f, transform.eulerAngles.y, 0f);
        }

        pose = new Vector3(xz.x, groundT + h, xz.y);
        Vector3 targetPoint = new(req.x, groundT + 1f, req.z);
        LastResult = new InspectResult
        {
            altitudeRequested = req.altitude,
            altitudeUsed = h,
            clamped = h > req.altitude + 0.05f,
            lineOfSightBlocked = TreeClearance.LineBlocked(pose, targetPoint),
            position = pose,
            pitch = req.pitch,
        };
    }

    /// <summary>Detiene al dron donde está (por ejemplo, persona encontrada).</summary>
    public void Stop()
    {
        if (IsInspecting) Cam.SetGimbal(90f, Cam.defaultFov);
        Inspection = null;
        Mover.enabled = false;
        Cam.autoCapture = false;
        State = DroneState.Stopped;
    }

    /// <summary>Retoma la ruta después de Stop (primero sube a la altura de crucero).</summary>
    public void Resume()
    {
        if (State == DroneState.Stopped) State = DroneState.Ascend;
    }

    void Update()
    {
        float dt = Time.deltaTime;
        switch (State)
        {
            case DroneState.Idle:
                if (!Mover.Finished) State = DroneState.Route;
                break;

            case DroneState.Route:
                if (Mover.Finished) { State = DroneState.Idle; RouteFinished?.Invoke(this); }
                break;

            case DroneState.Transit:
            {
                // horizontal a la altura actual (crucero, por encima de las copas)
                Vector3 p = transform.position;
                Vector3 target = new(pose.x, Mathf.Max(p.y, pose.y), pose.z);
                transform.position = Vector3.MoveTowards(p, target, Mover.speed * dt);
                Vector3 flat = new(target.x - p.x, 0f, target.z - p.z);
                if (flat.sqrMagnitude > 0.01f)
                    transform.rotation = Quaternion.RotateTowards(transform.rotation, Quaternion.LookRotation(flat), Mover.turnSpeed * dt);
                if ((transform.position - target).sqrMagnitude < 0.04f)
                {
                    Cam.SetGimbal(Inspection.pitch, Inspection.fov);
                    State = DroneState.Descend;
                }
                break;
            }

            case DroneState.Descend:
                transform.position = Vector3.MoveTowards(transform.position, pose, verticalSpeed * dt);
                transform.rotation = Quaternion.RotateTowards(transform.rotation, poseRotation, Mover.turnSpeed * dt);
                if ((transform.position - pose).sqrMagnitude < 0.01f && Quaternion.Angle(transform.rotation, poseRotation) < 1f)
                {
                    hoverTime = 0f;
                    shotsTaken = 0;
                    State = DroneState.Hover;
                    InspectionStarted?.Invoke(this, Inspection, LastResult);
                }
                break;

            case DroneState.Hover:
            {
                hoverTime += dt;
                float interval = Inspection.hoverSeconds / Inspection.captures;
                int due = Mathf.Min(Inspection.captures, Mathf.FloorToInt(hoverTime / Mathf.Max(0.01f, interval)));
                while (shotsTaken < due) { Cam.Capture(Inspection.id); shotsTaken++; }
                if (shotsTaken >= Inspection.captures)
                {
                    Cam.SetGimbal(90f, Cam.defaultFov);
                    State = DroneState.Ascend;
                }
                break;
            }

            case DroneState.Ascend:
            {
                Vector3 p = transform.position;
                float cruiseY = Mover.ToWorld(new Vector2(p.x, p.z)).y;
                Vector3 target = new(p.x, Mathf.Max(cruiseY, p.y), p.z);
                transform.position = Vector3.MoveTowards(p, target, verticalSpeed * dt);
                if ((transform.position - target).sqrMagnitude < 0.01f)
                {
                    InspectRequest done = Inspection;
                    Inspection = null;
                    Mover.enabled = true;
                    Cam.autoCapture = true;
                    Cam.ResetDistance();
                    State = Mover.Finished ? DroneState.Idle : DroneState.Route;
                    if (done != null) InspectionFinished?.Invoke(this, done, LastResult);
                }
                break;
            }
        }
    }

    void OnDrawGizmosSelected()
    {
        if (Inspection == null) return;
        Gizmos.color = Color.magenta;
        Vector3 t = new(Inspection.x, DroneMover.GroundHeight(Inspection.x, Inspection.z), Inspection.z);
        Gizmos.DrawWireSphere(t, 1.5f);
        Gizmos.DrawLine(pose, t);
        Gizmos.DrawWireCube(pose, Vector3.one);
    }
}

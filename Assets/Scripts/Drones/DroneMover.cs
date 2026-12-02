using System;
using System.Collections.Generic;
using UnityEngine;

/// <summary>
/// Mueve el dron por una lista de waypoints (x, z) a una altura fija sobre el terreno.
/// La ruta la decide agentpy (o SearchArea mientras no hay conexión); este script solo vuela.
/// </summary>
public class DroneMover : MonoBehaviour
{
    [Tooltip("Puntos de la ruta en coordenadas del mundo: x = X, y = Z. La altura la da 'altitude'.")]
    public List<Vector2> waypoints = new();

    [Tooltip("Altura de vuelo en metros sobre el terreno (los árboles miden hasta ~29 m).")]
    public float altitude = 40f;

    [Tooltip("Velocidad de crucero en m/s.")]
    public float speed = 8f;

    [Tooltip("Velocidad de giro (yaw) en grados por segundo.")]
    public float turnSpeed = 180f;

    [Tooltip("Distancia en metros a la que se considera alcanzado un waypoint.")]
    public float arriveTolerance = 0.5f;

    public bool loop;

    /// <summary>Índice del waypoint hacia el que vuela.</summary>
    public int CurrentIndex { get; private set; }
    public bool Finished => CurrentIndex >= waypoints.Count;

    /// <summary>Se lanza con el índice del waypoint recién alcanzado.</summary>
    public event Action<DroneMover, int> WaypointReached;

    public void SetWaypoints(IEnumerable<Vector2> points)
    {
        waypoints = new List<Vector2>(points);
        CurrentIndex = 0;
    }

    void Update()
    {
        if (Finished) return;

        Vector3 pos = transform.position;
        Vector3 target = ToWorld(waypoints[CurrentIndex]);
        Vector3 next = Vector3.MoveTowards(pos, target, speed * Time.deltaTime);
        transform.position = next;

        Vector3 flat = target - pos;
        flat.y = 0f;
        if (flat.sqrMagnitude > 0.01f)
        {
            Quaternion look = Quaternion.LookRotation(flat, Vector3.up);
            transform.rotation = Quaternion.RotateTowards(transform.rotation, look, turnSpeed * Time.deltaTime);
        }

        if ((target - next).sqrMagnitude <= arriveTolerance * arriveTolerance)
        {
            int reached = CurrentIndex++;
            if (loop && Finished) CurrentIndex = 0;
            WaypointReached?.Invoke(this, reached);
        }
    }

    /// <summary>Convierte un waypoint (x, z) en posición 3D a 'altitude' metros sobre el terreno.</summary>
    public Vector3 ToWorld(Vector2 p)
    {
        return new Vector3(p.x, GroundHeight(p.x, p.y) + altitude, p.y);
    }

    public static float GroundHeight(float x, float z)
    {
        Terrain t = Terrain.activeTerrain;
        return t ? t.SampleHeight(new Vector3(x, 0f, z)) + t.transform.position.y : 0f;
    }

    void OnDrawGizmosSelected()
    {
        if (waypoints == null || waypoints.Count == 0) return;
        Gizmos.color = Color.cyan;
        Vector3 prev = transform.position;
        for (int i = Application.isPlaying ? CurrentIndex : 0; i < waypoints.Count; i++)
        {
            Vector3 w = ToWorld(waypoints[i]);
            Gizmos.DrawLine(prev, w);
            Gizmos.DrawWireSphere(w, 0.75f);
            prev = w;
        }
    }
}

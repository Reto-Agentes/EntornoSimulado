using System.Collections.Generic;
using System.Linq;
using UnityEngine;

/// <summary>
/// Define el área de búsqueda (rectángulo en X/Z). Mientras no esté conectado agentpy,
/// puede repartirla en franjas entre los drones de la escena y darle a cada uno
/// un barrido en zigzag (lawnmower), igual que la versión en Python.
/// </summary>
public class SearchArea : MonoBehaviour
{
    [Tooltip("Esquina mínima (x, z) del área.")]
    public Vector2 min = new(10f, 10f);

    [Tooltip("Esquina máxima (x, z) del área.")]
    public Vector2 max = new(290f, 290f);

    [Tooltip("Ruta de prueba sin agentpy: reparte el área en franjas al iniciar Play.")]
    public bool assignTestRoutesOnStart = true;

    void Start()
    {
        if (assignTestRoutesOnStart) AssignStripRoutes();
    }

    [ContextMenu("Asignar rutas de prueba")]
    public void AssignStripRoutes()
    {
        List<DroneMover> drones = FindObjectsByType<DroneMover>(FindObjectsSortMode.None)
            .OrderBy(d => d.name).ToList();
        if (drones.Count == 0) return;

        float strip = (max.x - min.x) / drones.Count;
        for (int i = 0; i < drones.Count; i++)
        {
            DroneMover d = drones[i];
            var cam = d.GetComponent<DroneCapture>();
            float spacing = cam ? cam.FootprintAt(d.altitude) * (1f - cam.overlap) : 20f;
            float x0 = min.x + i * strip;
            d.SetWaypoints(Lawnmower(x0, x0 + strip, min.y, max.y, spacing));
        }
    }

    /// <summary>Barrido en zigzag: pasadas paralelas al eje Z, separadas como máximo 'spacing'.</summary>
    public static List<Vector2> Lawnmower(float xMin, float xMax, float zMin, float zMax, float spacing)
    {
        int passes = Mathf.Max(1, Mathf.CeilToInt((xMax - xMin) / spacing));
        float step = (xMax - xMin) / passes;
        var pts = new List<Vector2>();
        for (int i = 0; i < passes; i++)
        {
            float x = xMin + step * (i + 0.5f);
            bool up = i % 2 == 0;
            pts.Add(new Vector2(x, up ? zMin : zMax));
            pts.Add(new Vector2(x, up ? zMax : zMin));
        }
        return pts;
    }

    void OnDrawGizmos()
    {
        Gizmos.color = new Color(1f, 0.6f, 0f);
        float y = transform.position.y;
        Vector3 a = new(min.x, y, min.y), b = new(max.x, y, min.y), c = new(max.x, y, max.y), d = new(min.x, y, max.y);
        Gizmos.DrawLine(a, b); Gizmos.DrawLine(b, c); Gizmos.DrawLine(c, d); Gizmos.DrawLine(d, a);
    }
}

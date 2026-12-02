using System.Collections.Generic;
using UnityEngine;

/// <summary>
/// Marca a la persona buscada. Solo se usa como "verdad de terreno": saber dónde aparece en cada
/// captura (para el detector simulado, para evaluar a YOLO y para generar datasets). Los drones
/// NO usan esto para buscar.
/// </summary>
public class SearchTarget : MonoBehaviour
{
    public static readonly List<SearchTarget> All = new();

    const int MaxPoints = 3000;

    Vector3[] points;
    Vector3 cachedPos;
    Quaternion cachedRot;

    void OnEnable() => All.Add(this);
    void OnDisable() => All.Remove(this);

    /// <summary>Vértices de la malla (LOD0) en coordenadas del mundo, para sacar la silueta exacta.</summary>
    public Vector3[] WorldPoints
    {
        get
        {
            if (points == null || transform.position != cachedPos || transform.rotation != cachedRot) Rebuild();
            return points;
        }
    }

    public Vector3 Center
    {
        get
        {
            Vector3[] p = WorldPoints;
            if (p.Length == 0) return transform.position + Vector3.up * 0.9f;
            var b = new Bounds(p[0], Vector3.zero);
            foreach (var v in p) b.Encapsulate(v);
            return b.center;
        }
    }

    void Rebuild()
    {
        cachedPos = transform.position;
        cachedRot = transform.rotation;
        var lod = GetComponentInChildren<LODGroup>();
        Renderer[] renderers = lod && lod.lodCount > 0 ? lod.GetLODs()[0].renderers : GetComponentsInChildren<Renderer>();

        var all = new List<Vector3>();
        var baked = new Mesh();
        foreach (Renderer r in renderers)
        {
            if (!r) continue;
            if (r is SkinnedMeshRenderer smr && smr.sharedMesh)
            {
                smr.BakeMesh(baked, true); // pose actual, relativo al transform del renderer
                Matrix4x4 m = Matrix4x4.TRS(r.transform.position, r.transform.rotation, Vector3.one);
                foreach (var v in baked.vertices) all.Add(m.MultiplyPoint3x4(v));
            }
            else if (r.TryGetComponent(out MeshFilter mf) && mf.sharedMesh)
            {
                Matrix4x4 m = r.transform.localToWorldMatrix;
                foreach (var v in mf.sharedMesh.vertices) all.Add(m.MultiplyPoint3x4(v));
            }
        }
        Destroy(baked);

        int step = Mathf.Max(1, all.Count / MaxPoints);
        var sampled = new List<Vector3>(all.Count / step + 1);
        for (int i = 0; i < all.Count; i += step) sampled.Add(all[i]);
        points = sampled.ToArray();
    }
}

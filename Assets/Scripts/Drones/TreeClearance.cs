using System.Collections.Generic;
using UnityEngine;

/// <summary>
/// Altura de las copas a partir de los árboles del terreno (Terrain trees), para saber
/// hasta dónde puede bajar un dron sin chocar y estimar si un árbol tapa la línea de vista.
/// Modelo simple: cada árbol es un cilindro de radio = copa y alto = altura del prefab × escala.
/// </summary>
public static class TreeClearance
{
    struct Tree { public Vector2 xz; public float top; public float radius; public float baseY; }

    static List<Tree> trees;
    static Terrain cachedTerrain;

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]
    static void ResetCache() { trees = null; cachedTerrain = null; }

    static List<Tree> Trees
    {
        get
        {
            Terrain t = Terrain.activeTerrain;
            if (trees != null && cachedTerrain == t) return trees;
            trees = new List<Tree>();
            cachedTerrain = t;
            if (!t) return trees;

            TerrainData data = t.terrainData;
            TreePrototype[] protos = data.treePrototypes;
            var sizes = new Vector2[protos.Length]; // x = alto, y = radio de copa
            for (int i = 0; i < protos.Length; i++) sizes[i] = PrefabSize(protos[i].prefab);

            foreach (TreeInstance inst in data.treeInstances)
            {
                Vector3 world = t.transform.position + Vector3.Scale(inst.position, data.size);
                Vector2 s = sizes[inst.prototypeIndex];
                trees.Add(new Tree
                {
                    xz = new Vector2(world.x, world.z),
                    baseY = world.y,
                    top = world.y + s.x * inst.heightScale,
                    radius = s.y * inst.widthScale,
                });
            }
            return trees;
        }
    }

    static Vector2 PrefabSize(GameObject prefab)
    {
        if (!prefab) return new Vector2(20f, 5f);
        bool any = false;
        var b = new Bounds();
        Matrix4x4 toRoot = prefab.transform.worldToLocalMatrix;
        foreach (var mf in prefab.GetComponentsInChildren<MeshFilter>(true))
        {
            if (!mf.sharedMesh) continue;
            Matrix4x4 m = toRoot * mf.transform.localToWorldMatrix;
            Bounds mb = mf.sharedMesh.bounds;
            for (int i = 0; i < 8; i++)
            {
                Vector3 corner = mb.center + Vector3.Scale(mb.extents, new Vector3((i & 1) == 0 ? -1 : 1, (i & 2) == 0 ? -1 : 1, (i & 4) == 0 ? -1 : 1));
                Vector3 p = m.MultiplyPoint3x4(corner);
                if (!any) { b = new Bounds(p, Vector3.zero); any = true; } else b.Encapsulate(p);
            }
        }
        return any ? new Vector2(b.max.y, Mathf.Max(b.extents.x, b.extents.z) * 0.6f) : new Vector2(20f, 5f);
    }

    /// <summary>Altura (Y del mundo) de la copa más alta cuya proyección cae a menos de 'radius' del punto.</summary>
    public static float CanopyTop(Vector2 xz, float radius)
    {
        float top = float.NegativeInfinity;
        foreach (Tree tr in Trees)
        {
            float reach = radius + tr.radius;
            if ((tr.xz - xz).sqrMagnitude <= reach * reach && tr.top > top) top = tr.top;
        }
        return top;
    }

    /// <summary>Y mínima del mundo a la que el dron puede quedarse en (x, z) sin tocar copas ni el suelo.</summary>
    public static float SafeHeight(Vector2 xz, InspectionSettings s)
    {
        float ground = DroneMover.GroundHeight(xz.x, xz.y);
        return Mathf.Max(ground + s.minAgl, CanopyTop(xz, s.clearanceRadius) + s.treeMargin);
    }

    /// <summary>
    /// Estimación: ¿algún árbol se cruza entre 'from' y 'to'? Se ignoran los 2 m finales
    /// para no contar el árbol junto al que está la persona como bloqueo total.
    /// </summary>
    public static bool LineBlocked(Vector3 from, Vector3 to)
    {
        Vector2 a = new(from.x, from.z), b = new(to.x, to.z);
        Vector2 ab = b - a;
        float len = ab.magnitude;
        if (len < 0.01f) return false;
        foreach (Tree tr in Trees)
        {
            float t = Mathf.Clamp01(Vector2.Dot(tr.xz - a, ab) / (len * len));
            if (t * len > len - 2f) continue;
            if ((a + ab * t - tr.xz).magnitude > tr.radius * 0.7f) continue;
            float lineY = Mathf.Lerp(from.y, to.y, t);
            if (lineY < tr.top && lineY > tr.baseY + 2f) return true; // la línea pasa por la copa
        }
        return false;
    }
}

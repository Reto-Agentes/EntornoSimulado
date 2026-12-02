using System.IO;
using UnityEditor;
using UnityEngine;

/// <summary>
/// Crea nuestros prefabs de personas (Assets/Prefabs/Personas) a partir del asset
/// "NPC Casual Set 00" sin modificarlo: cada prefab anida el personaje original y le aplica
///  - los materiales URP del propio asset (MaterialsUPR) en lugar de los Built-in,
///  - los brazos abajo (los modelos vienen en pose T y sin animaciones),
///  - LODs que nunca se ocultan, para que la persona siga apareciendo vista desde el dron.
/// Requiere tener importado el asset (Package Manager > My Assets > NPC Casual Set).
/// </summary>
public static class PersonaPrefabBuilder
{
    const string NpcFolder = "Assets/npc_casual_set_00";
    const string NpcPrefabs = NpcFolder + "/Prefabs";
    const string UrpMaterials = NpcFolder + "/MaterialsUPR";
    const string OutFolder = "Assets/Prefabs/Personas";

    [MenuItem("Drones/Crear prefabs de personas (NPC Casual Set)")]
    public static void BuildAll()
    {
        if (!AssetDatabase.IsValidFolder(NpcPrefabs))
        {
            EditorUtility.DisplayDialog("Falta el asset",
                "Importa 'NPC Casual Set 00' desde Package Manager > My Assets.", "OK");
            return;
        }
        if (!AssetDatabase.IsValidFolder(OutFolder)) AssetDatabase.CreateFolder("Assets/Prefabs", "Personas");

        int count = 0;
        foreach (string guid in AssetDatabase.FindAssets("npc_csl_00_character t:Prefab", new[] { NpcPrefabs }))
        {
            string path = AssetDatabase.GUIDToAssetPath(guid);
            if (Path.GetDirectoryName(path).Replace('\\', '/') != NpcPrefabs) continue; // solo personajes completos
            Build(path);
            count++;
        }
        AssetDatabase.SaveAssets();
        Debug.Log($"Personas: {count} prefabs creados en {OutFolder}");
    }

    public static GameObject Build(string npcPrefabPath)
    {
        var source = AssetDatabase.LoadAssetAtPath<GameObject>(npcPrefabPath);
        string id = source.name.Replace("npc_csl_00_character_", "");
        var root = new GameObject("Persona_" + id);
        var model = (GameObject)PrefabUtility.InstantiatePrefab(source, root.transform);

        UseUrpMaterials(model);
        LowerArms(model);
        NeverCullLods(model);

        var col = root.AddComponent<CapsuleCollider>();
        col.center = new Vector3(0f, 0.9f, 0f);
        col.height = 1.8f;
        col.radius = 0.25f;

        GameObject prefab = PrefabUtility.SaveAsPrefabAsset(root, $"{OutFolder}/{root.name}.prefab");
        Object.DestroyImmediate(root);
        return prefab;
    }

    static void UseUrpMaterials(GameObject model)
    {
        foreach (var r in model.GetComponentsInChildren<Renderer>(true))
        {
            Material[] mats = r.sharedMaterials;
            bool changed = false;
            for (int i = 0; i < mats.Length; i++)
            {
                if (!mats[i]) continue;
                var urp = AssetDatabase.LoadAssetAtPath<Material>($"{UrpMaterials}/{mats[i].name}.mat");
                if (urp && urp != mats[i]) { mats[i] = urp; changed = true; }
                else if (!urp) Debug.LogWarning($"Sin material URP para {mats[i].name}", r);
            }
            if (changed) r.sharedMaterials = mats;
        }
    }

    static void LowerArms(GameObject model)
    {
        var anim = model.GetComponent<Animator>();
        if (!anim || !anim.isHuman) return;
        Lower(anim, HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm);
        Lower(anim, HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm);
        anim.enabled = false; // sin controlador: que no reinicie la pose
    }

    static void Lower(Animator anim, HumanBodyBones upperBone, HumanBodyBones lowerBone)
    {
        Transform upper = anim.GetBoneTransform(upperBone), lower = anim.GetBoneTransform(lowerBone);
        if (!upper || !lower) return;
        Vector3 dir = (lower.position - upper.position).normalized;
        Vector3 outward = Vector3.ProjectOnPlane(dir, Vector3.up).normalized;
        Vector3 target = (Vector3.down + outward * 0.3f).normalized; // brazo casi pegado al cuerpo
        upper.rotation = Quaternion.FromToRotation(dir, target) * upper.rotation;
    }

    static void NeverCullLods(GameObject model)
    {
        foreach (var group in model.GetComponentsInChildren<LODGroup>(true))
        {
            LOD[] lods = group.GetLODs();
            if (lods.Length == 0) continue;
            lods[^1].screenRelativeTransitionHeight = 0f;
            group.SetLODs(lods);
        }
    }
}

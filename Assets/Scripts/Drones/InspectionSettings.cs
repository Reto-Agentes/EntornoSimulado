using UnityEngine;

/// <summary>
/// Configuración global de las acciones de inspección. Va en un objeto de la escena (Simulacion).
/// Las acciones se pueden prender/apagar aquí o desde Python con el mensaje "config".
/// </summary>
public class InspectionSettings : MonoBehaviour
{
    public static InspectionSettings Instance { get; private set; }

    [Header("Acciones habilitadas")]
    [Tooltip("Bajar sobre el punto con la cámara vertical.")]
    public bool enableDescend = true;
    [Tooltip("Ver a la persona de lado: el dron se aleja del punto y lo mira con la cámara inclinada.")]
    public bool enableOblique = false;

    [Header("Bajar (valores por defecto si el mensaje no los trae)")]
    public float descendAltitude = 15f;
    public float descendFov = 30f;

    [Header("De lado (valores por defecto)")]
    [Tooltip("Altura sobre el suelo del punto inspeccionado.")]
    public float obliqueAltitude = 20f;
    [Tooltip("Inclinación de la cámara bajo el horizonte (90 = vertical).")]
    [Range(15f, 80f)] public float obliquePitch = 45f;
    public float obliqueFov = 30f;

    [Header("Comunes")]
    public float hoverSeconds = 3f;
    public int captures = 2;

    [Header("Seguridad")]
    [Tooltip("Metros libres sobre la copa más alta cercana.")]
    public float treeMargin = 4f;
    [Tooltip("Radio (m) alrededor del dron que se revisa en busca de copas.")]
    public float clearanceRadius = 4f;
    [Tooltip("Altura mínima sobre el suelo.")]
    public float minAgl = 6f;

    void Awake() => Instance = this;
    void OnDestroy() { if (Instance == this) Instance = null; }
}

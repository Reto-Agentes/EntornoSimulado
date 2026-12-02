using System;
using System.IO;
using UnityEngine;
using UnityEngine.Rendering;

/// <summary>Datos de una captura: imagen JPG, pose de la cámara y verdad de terreno de la persona.</summary>
public class CaptureInfo
{
    public int seq;
    public float time;
    public string inspectId;          // null si la captura es del barrido
    public Vector3 dronePos;
    public float yaw;
    public Vector3 camPos, camForward, camUp, camRight;
    public float fov;                 // vertical, en grados (la imagen es cuadrada)
    public int resolution;
    public float groundY;             // altura del suelo bajo el dron
    public float footprint;           // lado del cuadrado de suelo visto con cámara vertical
    public byte[] jpg;

    // Verdad de terreno (solo para evaluar / detector simulado; los agentes no deberían usarla)
    public bool gtVisible;            // la persona cae dentro de la imagen
    public bool gtOccluded;           // estimación: una copa tapa la línea de vista
    public Rect gtBox;                // en píxeles, origen arriba-izquierda
}

/// <summary>
/// Cámara del dron (gimbal). En el barrido toma capturas cada cierta distancia recorrida;
/// durante una inspección el DroneController las pide a mano. Guarda JPG + CSV en Capturas/
/// y lanza Captured para que DroneBridge las mande por WebSocket.
/// </summary>
public class DroneCapture : MonoBehaviour
{
    [Tooltip("Cámara que apunta hacia el suelo. Se renderiza solo al capturar.")]
    public Camera captureCamera;

    [Tooltip("Resolución cuadrada de la captura (entrada nativa de YOLO: 640).")]
    public int resolution = 640;

    [Tooltip("Campo de visión vertical en el barrido. Menos grados = más zoom = persona más grande.")]
    public float defaultFov = 30f;

    [Tooltip("Traslape entre capturas consecutivas y entre pasadas (0.3 = 30 %).")]
    [Range(0f, 0.9f)] public float overlap = 0.3f;

    [Tooltip("Metros entre capturas. 0 = calcularlo con la huella de la cámara y el traslape.")]
    public float fixedSpacing;

    [Tooltip("Capturar automáticamente por distancia recorrida (barrido).")]
    public bool autoCapture = true;

    [Tooltip("Guardar las capturas en disco (carpeta Capturas/ en la raíz del proyecto).")]
    public bool saveToDisk = true;

    public event Action<DroneCapture, CaptureInfo> Captured;

    public int CaptureCount { get; private set; }
    public float Pitch { get; private set; } = 90f;

    RenderTexture rt;
    Texture2D tex;
    Vector3 lastPos;
    float travelled;
    static string sessionFolder;

    void Start()
    {
        if (!captureCamera) captureCamera = GetComponentInChildren<Camera>();
        rt = new RenderTexture(resolution, resolution, 24) { name = name + " Capture" };
        captureCamera.targetTexture = rt;
        captureCamera.enabled = false; // solo renderiza cuando capturamos
        tex = new Texture2D(resolution, resolution, TextureFormat.RGB24, false);
        SetGimbal(90f, defaultFov);
        lastPos = transform.position;
    }

    void OnDestroy()
    {
        if (captureCamera) captureCamera.targetTexture = null;
        if (rt) rt.Release();
        Destroy(rt);
        Destroy(tex);
    }

    void LateUpdate()
    {
        Vector3 pos = transform.position;
        float step = Vector2.Distance(new Vector2(pos.x, pos.z), new Vector2(lastPos.x, lastPos.z));
        lastPos = pos;
        if (!autoCapture) return;

        travelled += step;
        if (travelled >= Spacing)
        {
            travelled = 0f;
            Capture();
        }
    }

    /// <summary>Inclinación bajo el horizonte (90 = mirando recto abajo) y campo de visión.</summary>
    public void SetGimbal(float pitch, float fov)
    {
        Pitch = pitch;
        captureCamera.transform.localRotation = Quaternion.Euler(pitch, 0f, 0f);
        captureCamera.fieldOfView = fov;
    }

    public void ResetDistance() => travelled = 0f;

    public float HeightAboveGround =>
        Mathf.Max(1f, transform.position.y - DroneMover.GroundHeight(transform.position.x, transform.position.z));

    /// <summary>Lado en metros del cuadrado de suelo que vería la cámara vertical con el FOV del barrido.</summary>
    public float FootprintWidth => FootprintAt(HeightAboveGround);

    public float FootprintAt(float heightAboveGround) =>
        2f * heightAboveGround * Mathf.Tan(defaultFov * 0.5f * Mathf.Deg2Rad);

    public float Spacing => fixedSpacing > 0f ? fixedSpacing : Mathf.Max(1f, FootprintWidth * (1f - overlap));

    public CaptureInfo Capture(string inspectId = null)
    {
        var request = new RenderPipeline.StandardRequest { destination = rt };
        if (RenderPipeline.SupportsRenderRequest(captureCamera, request))
            RenderPipeline.SubmitRenderRequest(captureCamera, request);
        else
            captureCamera.Render();

        RenderTexture prev = RenderTexture.active;
        RenderTexture.active = rt;
        tex.ReadPixels(new Rect(0, 0, resolution, resolution), 0, 0);
        tex.Apply();
        RenderTexture.active = prev;

        CaptureCount++;
        Transform ct = captureCamera.transform;
        var info = new CaptureInfo
        {
            seq = CaptureCount,
            time = Time.time,
            inspectId = inspectId,
            dronePos = transform.position,
            yaw = transform.eulerAngles.y,
            camPos = ct.position,
            camForward = ct.forward,
            camUp = ct.up,
            camRight = ct.right,
            fov = captureCamera.fieldOfView,
            resolution = resolution,
            groundY = DroneMover.GroundHeight(transform.position.x, transform.position.z),
            footprint = FootprintWidth,
            jpg = tex.EncodeToJPG(90),
        };
        FillGroundTruth(info);

        if (saveToDisk) Save(info);
        Captured?.Invoke(this, info);
        return info;
    }

    void FillGroundTruth(CaptureInfo info)
    {
        foreach (SearchTarget target in SearchTarget.All)
        {
            float xMin = float.MaxValue, yMin = float.MaxValue, xMax = float.MinValue, yMax = float.MinValue;
            bool inFront = false;
            foreach (Vector3 point in target.WorldPoints)
            {
                Vector3 v = captureCamera.WorldToViewportPoint(point);
                if (v.z <= 0f) continue;
                inFront = true;
                float px = v.x * resolution, py = (1f - v.y) * resolution;
                xMin = Mathf.Min(xMin, px); xMax = Mathf.Max(xMax, px);
                yMin = Mathf.Min(yMin, py); yMax = Mathf.Max(yMax, py);
            }
            if (!inFront || xMax < 0 || yMax < 0 || xMin > resolution || yMin > resolution) continue;

            xMin = Mathf.Clamp(xMin, 0, resolution); xMax = Mathf.Clamp(xMax, 0, resolution);
            yMin = Mathf.Clamp(yMin, 0, resolution); yMax = Mathf.Clamp(yMax, 0, resolution);
            info.gtVisible = true;
            info.gtBox = Rect.MinMaxRect(xMin, yMin, xMax, yMax);
            info.gtOccluded = TreeClearance.LineBlocked(info.camPos, target.Center);
            return;
        }
    }

    void Save(CaptureInfo info)
    {
        if (sessionFolder == null)
        {
            string root = Application.isEditor
                ? Path.Combine(Application.dataPath, "..", "Capturas")
                : Path.Combine(Application.persistentDataPath, "Capturas");
            sessionFolder = Path.GetFullPath(Path.Combine(root, DateTime.Now.ToString("yyyyMMdd_HHmmss")));
            Directory.CreateDirectory(sessionFolder);
            File.WriteAllText(Path.Combine(sessionFolder, "capturas.csv"),
                "archivo,dron,tiempo,inspeccion,x,y,z,yaw,pitch,fov,persona_visible,persona_ocluida,caja_x1,caja_y1,caja_x2,caja_y2\n");
            Debug.Log($"Capturas en {sessionFolder}");
        }

        string file = $"{name}_{info.seq:D4}{(info.inspectId != null ? "_insp" : "")}.jpg";
        File.WriteAllBytes(Path.Combine(sessionFolder, file), info.jpg);
        Rect g = info.gtBox;
        string line = string.Format(System.Globalization.CultureInfo.InvariantCulture,
            "{0},{1},{2:F2},{3},{4:F2},{5:F2},{6:F2},{7:F1},{8:F0},{9:F0},{10},{11},{12:F0},{13:F0},{14:F0},{15:F0}\n",
            file, name, info.time, info.inspectId ?? "", info.dronePos.x, info.dronePos.y, info.dronePos.z, info.yaw,
            Pitch, info.fov, info.gtVisible ? 1 : 0, info.gtOccluded ? 1 : 0, g.xMin, g.yMin, g.xMax, g.yMax);
        File.AppendAllText(Path.Combine(sessionFolder, "capturas.csv"), line);
    }

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]
    static void ResetSession() => sessionFolder = null;
}

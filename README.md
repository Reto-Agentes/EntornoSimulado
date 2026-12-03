# EntornoSimulado — Gemelo digital en Unity

Parte de Unity del reto **Edge AI & Swarm Robotics** (Intel · Tecnológico de Monterrey). Simula un bosque con un enjambre de 3 drones que barren el área, toman capturas con una cámara cenital y las envían a Python (AgentPy + YOLO/OpenVINO) para buscar a una persona.

> Estado: base del entorno y de los drones (rama `BaseUnityAndre`). La integración con `Control-Central` todavía está pendiente (ver [Pendientes](#pendientes)).

---

## Requisitos

| Herramienta | Versión |
|---|---|
| Unity | **6000.3.28f1** (no abrir con otra versión: Unity actualiza el proyecto y genera cambios en muchos archivos) |
| Render pipeline | URP (ya configurado) |
| Git LFS | Necesario: el terreno y su textura se guardan con LFS |

### Librerías de la Asset Store (obligatorias)

No vienen en el repositorio porque la licencia de la Asset Store no permite redistribuirlas. Sin ellas la escena abre **sin árboles y sin personas**.

| Paquete | Uso | Carpeta esperada |
|---|---|---|
| [NPC Casual Set 00](https://assetstore.unity.com/packages/3d/characters/humanoids/humans/npc-casual-set-00-326131) | Modelos de las personas | `Assets/npc_casual_set_00/` |
| [Conifers [BOTD]](https://assetstore.unity.com/packages/3d/vegetation/trees/conifers-botd-142076) | Árboles del terreno | `Assets/Forst/` |

Las dos carpetas están en `.gitignore`. La escena las referencia por su GUID, así que se conectan solas al importarlas.

---

## Instalación

1. Clonar el repositorio con LFS:
   ```bash
   git lfs install
   git clone -b BaseUnityAndre https://github.com/Reto-Agentes/EntornoSimulado.git
   ```
   Si `Assets/Environment/Terreno/Terreno_Bosque.asset` pesa unos cuantos bytes, LFS no descargó el archivo real: correr `git lfs pull`.
2. En Unity Hub: **Proyectos → Agregar → Desde disco** y elegir la carpeta. Abrir con **6000.3.28f1**.
3. Agregar los dos paquetes a tu cuenta desde los links de arriba (**Add to My Assets**).
4. En Unity: **Window → Package Manager → My Assets**, seleccionar cada paquete → **Download** → **Import** (dejar todo marcado).
5. Abrir la escena **`Assets/Scenes/BosqueBusqueda`** y dar Play.

---

## Escena `BosqueBusqueda`

| Objeto | Qué contiene |
|---|---|
| `Terreno_Bosque` | Terreno con relieve y árboles de Conifers [BOTD] pintados en él |
| `Drones` | `Dron_1`, `Dron_2`, `Dron_3` (instancias de `Prefabs/Dron`) |
| `Persona` | Persona objetivo (`SearchTarget`) |
| `AreaBusqueda` | `SearchArea`: rectángulo de búsqueda de (10, 10) a (290, 290) en X/Z |
| `Simulacion` | `DroneBridge` (conexión con Python) e `InspectionSettings` (configuración de inspección) |
| `Camara_General` | Cámara para ver la simulación |

Sin servidor de Python, `SearchArea` reparte el área en franjas y le da a cada dron un barrido en zigzag, así que la escena funciona sola para pruebas.

### Valores por defecto de los drones

| Parámetro | Valor |
|---|---|
| Altura de vuelo | 40 m sobre el terreno (los árboles miden hasta ~29 m) |
| Velocidad | 8 m/s |
| Cámara (`CamaraYOLO`) | 640×640, FOV vertical 30°, apuntando hacia abajo |
| Traslape entre capturas y pasadas | 30 % |
| Capturas | Por distancia recorrida (≈ huella × (1 − traslape)) |

---

## Scripts

### `Assets/Scripts/Drones/`
| Script | Función |
|---|---|
| `DroneMover` | Sigue una lista de waypoints (x, z) a altura fija sobre el terreno; gira solo en yaw. |
| `DroneCapture` | Cámara del dron (gimbal). Captura por distancia, genera el JPG, guarda la pose de la cámara y la caja real de la persona. |
| `DroneController` | Máquina de estados: `Route → Transit → Descend → Hover → Ascend → Route`. Inspecciona un punto (bajar o verlo de lado) y retoma la ruta. |
| `InspectionSettings` | Parámetros de inspección: altura al bajar (15 m), modo de lado (20 m, 45°), capturas, márgenes de seguridad. |
| `SearchArea` | Área de búsqueda y rutas de prueba en zigzag. |
| `SearchTarget` | Marca a la persona buscada. Solo se usa como verdad de terreno para evaluar; los drones no la usan para buscar. |
| `TreeClearance` | Altura de las copas de los árboles para no chocar al bajar y estimar si un árbol tapa la vista. |

### `Assets/Scripts/Network/`
| Script | Función |
|---|---|
| `DroneBridge` | Cliente WebSocket hacia `ws://localhost:8765`. Reintenta la conexión cada 3 s. |
| `DroneMessages` | Clases de los mensajes JSON. |

### `Assets/Scripts/Editor/`
| Script | Función |
|---|---|
| `PersonaPrefabBuilder` | Menú **Drones → Crear prefabs de personas (NPC Casual Set)**: regenera los prefabs de `Prefabs/Personas` con materiales URP, brazos abajo y LODs visibles desde el aire. |

---

## Comunicación con Python (protocolo actual de Unity)

Coordenadas en metros, sistema de Unity (X y Z en el suelo, Y hacia arriba).

**Unity → Python**

| `type` | Cuándo | Contenido principal |
|---|---|---|
| `hello` | Al conectar | Drones, área de búsqueda, resolución, FOV, traslape |
| `telemetry` | 2 veces por segundo por dron | Estado, posición, altura sobre el suelo, yaw, waypoint actual |
| `capture` | En cada captura | Pose del dron y de la cámara, FOV, huella; **le sigue un mensaje binario con el JPG** |
| `inspect_started` / `inspect_done` / `inspect_rejected` | Durante una inspección | Punto, altura usada, si la vista está tapada |
| `route_done` | Al terminar la ruta | Nombre del dron |

**Python → Unity**

| `type` | Efecto |
|---|---|
| `set_route` | Asigna waypoints (y opcionalmente altura y velocidad) a un dron o a `"all"` |
| `inspect` | Inspecciona un punto (`mode`: `"bajar"` o `"lado"`) y después retoma la ruta |
| `stop` / `resume` | Detiene al dron o retoma su ruta |
| `config` | Activa o desactiva los modos de inspección |

---

## Detección y coordinación en Python (`Control-Central`)

La visión por computadora y la coordinación multiagente viven en el repositorio hermano
[`Control-Central`](https://github.com/Reto-Agentes/Control-Central/blob/main/README.md).
Su paquete `Deteccion/` está copiado en este proyecto para poder ajustar la detección y la
proyección junto a la escena; el orquestador AgentPy se queda en el otro repositorio.

| Componente | Dónde vive | Función |
|---|---|---|
| `Deteccion/` | este repo | Librería **en memoria** (no abre puertos): decodifica el JPEG del frame, infiere con OpenVINO y proyecta las cajas al suelo de Unity |
| `Deteccion/Entrenamiento/` | este repo | Scripts de preparación de VisDrone, entrenamiento y los pesos ya exportados |
| `Agentes/` (`SearchModel`, `DroneAgent`, `OrquestadorSwarm`) | repo `Control-Central` | Reparte franjas, genera rutas en zigzag, filtra detecciones y manda rutas/comandos a Unity |

### Librería `Deteccion/`

| Archivo | Función |
|---|---|
| `config.py` | `ConfigDeteccion`: variante `n`/`s` (por defecto `s`), dispositivo OpenVINO (por defecto `GPU.0`), `imgsz=960`, confianza `0.25`, IoU `0.45`, FOV `30°`, altura por defecto `40 m`, resolución esperada `640×640` |
| `detector.py` | `Detector` con OpenVINO nativo (`ov.Core` + `ov.AsyncInferQueue`): compila el `.xml`, advierte si el `imgsz` no coincide con `metadata.yaml`, aplica *letterbox* y *NMS* |
| `proyeccion.py` | `bbox_a_mundo()` y `calcular_huella_suelo()`: caja normalizada + `pos[1]` + `yaw` → coordenadas `(wx, wz)` del suelo (cámara nadir) |
| `servicio.py` | `ServicioDeteccion`: `procesar_mensaje()` asíncrono, `procesar_frame_bgr()` síncrono para pruebas, `cerrar()` y context managers síncronos/asíncronos |
| `cliente_prueba.py` | Prueba en memoria con 2 drones simulados y un payload inválido, sin WebSocket |
| `YOLO_to_OpenVINO.py` | Exporta los `.pt` a OpenVINO |

Los pesos están en `Deteccion/Entrenamiento/Modelos/`: `VisDrone-n.pt`, `VisDrone-s.pt` y los
exports FP16 `VisDrone-{n,s}_640_openvino_model/`, `VisDrone-{n,s}_960_openvino_model/` y
`VisDrone-{n,s}_openvino_model/`. `ConfigDeteccion` usa
`VisDrone-{variante}_{imgsz}_openvino_model` si existe (con los valores por defecto, `s` e
`imgsz=960`, carga `VisDrone-s_960_openvino_model/`) y, si no, cae a
`VisDrone-{variante}_openvino_model/`. La ruta se resuelve sola, así que el paquete se puede
importar desde cualquier directorio de trabajo.

### Contrato de entrada y salida

`ServicioDeteccion.procesar_mensaje()` recibe el frame tal como lo define `Control-Central`:

```json
{
  "frame_id": 124,
  "drone_id": "dron_2",
  "pos": [10.5, 40.0, -25.0],
  "yaw": 90.0,
  "image": "<JPEG en Base64>"
}
```

Los cinco campos son obligatorios; si falta alguno o un valor no es válido, devuelve
`{"error": ..., "frame_id": ..., "drone_id": ...}` sin lanzar la excepción. Si el frame es válido:

```python
{
    "frame_id": 124,
    "drone_id": "dron_2",
    "pos": [10.5, 40.0, -25.0],
    "yaw": 90.0,
    "detections": [
        {"conf": 0.87, "bbox": [0.42, 0.51, 0.45, 0.56], "world_pos": [12.34, -24.1]}
    ],
    "inference_ms": 18.4,
}
```

Uso como librería, igual que lo hace el orquestador:

```python
from Deteccion import ServicioDeteccion, ConfigDeteccion

async with ServicioDeteccion(ConfigDeteccion(variante_modelo="s", dispositivo="GPU.0")) as vision:
    resultado = await vision.procesar_mensaje(payload_unity)
```

### Entrenamiento

1. `Entrenamiento/filtrar_dataset.py` conserva solo `pedestrian` y `person sitting or riding`
   de VisDrone.
2. `Entrenamiento/fusionar-clases.py` y `agregar_test.py` fusionan ambas en una clase única
   `person` (id `0`), definida en `Entrenamiento/visdrone_1cls.yaml`.
3. `Entrenamiento/train.py` entrena **YOLO26n** y **YOLO26s** a `imgsz=960`, 100 épocas, para
   detectar personas pequeñas vistas desde ~40 m; `validate.py` y `test.py` reportan mAP50,
   mAP50-95, precisión y recall.

El dataset procesado (`VisDrone_1Clase/`) no está en el repositorio; hay que regenerarlo con los
scripts a partir de VisDrone. Los pesos ya entrenados y exportados sí están versionados.

### Orquestador (repo `Control-Central`)

`Agentes/orquestador.py` levanta `OrquestadorSwarm` en `ws://0.0.0.0:8766`, inicializa
`ServicioDeteccion` dentro del mismo proceso y, al conectarse Unity, envía `ASIGNAR_RUTA`.
Después procesa cada frame con la detección en memoria y responde con `ACTUALIZACION_MISION`
cuando hay comandos nuevos. `SearchModel` reparte el mapa en una franja por dron (3 drones por
defecto), calcula el espaciamiento con la huella de cámara y un traslape de `0.25`, fija
`distancia_captura = 0.7 * spacing`, acepta detecciones con `conf >= 0.55`, descarta duplicados
a menos de `5.0 m` y pasa al dron a `HOVER_OBJETIVO`. `DroneAgent` avanza de waypoint con
tolerancia de `1.5 m`. El detalle completo está en el README de `Control-Central`.

### Diferencia de protocolo con `DroneBridge`

El cliente de este repo (`Assets/Scripts/Network/DroneBridge.cs`) apunta a `ws://localhost:8765`
y usa mensajes con `type` (`hello`, `telemetry`, `capture` seguido de un binario JPG,
`set_route`, `inspect`, `stop`, `resume`, `config`). El orquestador de `Control-Central` espera
`ws://127.0.0.1:8766` y mensajes con `tipo`, con la imagen en Base64 dentro del JSON. Las dos
partes **no se hablan todavía**; alinear puerto y contrato es el primer pendiente de la
integración (ver [Pendientes](#pendientes)).

`benchmark.py` (comparativa de latencia/FPS entre variantes y `imgsz`) existe solo en el repo
`Control-Central`; esta copia de `Deteccion/` no lo incluye.

---

## Capturas

Cada captura se guarda en `Capturas/<fecha_hora>/` (en la raíz del proyecto) junto con `capturas.csv`, que incluye la pose y la caja real de la persona. Sirven para evaluar a YOLO o generar datasets. La carpeta está en `.gitignore`.

---

## Problemas conocidos

- **Advertencias de Burst ("blocked by a Windows code integrity policy")**: Windows bloquea las DLL que Burst compila. No afecta al proyecto; se pueden quitar en **Jobs → Burst → Enable Compilation**.
- **Personas en rosa**: correr **Drones → Crear prefabs de personas (NPC Casual Set)**.
- **Terreno vacío o error al cargar `Terreno_Bosque.asset`**: el archivo no se descargó por LFS. Correr `git lfs pull`.

---

## Pendientes

- Alinear el protocolo con `Control-Central` (puertos 8765/8766, formato de frames, nombres `dron_1`…, tamaño del área de búsqueda).
- Teleoperación de los drones.
- Detección de colisiones y métricas (FPS, latencia, tiempo hasta encontrar a la persona, colisiones).
- Visualización de estados y del consenso entre drones.

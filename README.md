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
| `Drones` | `dron_1`, `dron_2`, `dron_3` (instancias de `Prefabs/Dron`; los nombres deben coincidir con los `drone_id` de Control-Central) |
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

"""
Configuración centralizada del módulo de detección y proyección geométrica con OpenVINO nativo.

Este módulo define los parámetros del modelo YOLO exportado a OpenVINO, la configuración
geométrica de la cámara nadir de Unity y los recursos de concurrencia para el preprocesamiento.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

# Directorio base (Deteccion/) calculado dinámicamente sin importar desde dónde se importe el paquete
DIR_DETECCION = Path(__file__).resolve().parent
DIR_MODELOS = DIR_DETECCION / "Entrenamiento" / "Modelos"


@dataclass(frozen=True)
class ConvencionEjes:
    """
    Parámetros para ajustar la convención geométrica entre la cámara nadir y el mundo 3D de Unity.

    Valores por defecto corresponden a Unity estándar (Left-Handed, Y-up):
    - Yaw positivo gira en sentido horario visto desde arriba (+Y).
    - Cámara en nadir (pitch = +90°) con el tope de la imagen (cy=0) apuntando al frente del dron
      y la derecha de la imagen (cx=1) apuntando a la derecha del dron.

    Attributes:
        sentido_yaw_horario: True si el ángulo yaw crece en sentido horario visto desde arriba.
        invertir_eje_x_imagen: True para invertir horizontalmente la coordenada X normalizada de la imagen.
        invertir_eje_y_imagen: True para invertir verticalmente la coordenada Y normalizada de la imagen.
        yaw_offset_deg: Desfase constante en grados que se suma al yaw reportado por el dron.
    """

    sentido_yaw_horario: bool = True
    invertir_eje_x_imagen: bool = False
    invertir_eje_y_imagen: bool = False
    yaw_offset_deg: float = 0.0


@dataclass
class ConfigDeteccion:
    """
    Configuración global de la librería de detección con OpenVINO nativo.

    Attributes:
        variante_modelo: Variante del modelo entrenado en VisDrone ('n' para nano, 's' para small).

        ruta_modelo_personalizada: Ruta opcional a otra carpeta de modelo OpenVINO (.xml/.bin).

        dispositivo: Dispositivo de ejecución OpenVINO ('CPU', 'GPU', 'GPU.0', 'GPU.1', 'NPU' o 'AUTO').

        performance_hint: Estrategia de OpenVINO ('LATENCY' para menor tiempo por frame,
            'THROUGHPUT' para procesar múltiples drones en paralelo mediante streams).

        num_infer_requests: Cantidad de slots en AsyncInferQueue (0 = óptimo automático de OpenVINO).

        imgsz: Resolución cuadrada de entrada del modelo OpenVINO en píxeles (ej. 960).

        conf_thres: Umbral mínimo de confianza para aceptar una detección antes de NMS.

        iou_thres: Umbral IoU para Non-Maximum Suppression (NMS).

        max_det: Número máximo de detecciones devueltas por frame después de NMS.

        unity_res_esperada: Resolución (ancho, alto) esperada de los frames enviados por Unity.

        fov_horizontal_deg: Campo de visión (FOV) horizontal de la cámara virtual en grados.

        altura_default_m: Altura de respaldo en metros cuando la coordenada Y (pos[1]) es <= 0.

        convencion_ejes: Configuración de orientación de ejes entre la imagen 2D y el plano (X, Z).

        max_workers_preproc: Número de hilos en ThreadPoolExecutor para decodificar Base64/JPEG y letterbox.
    """

    # --- Selección de modelo y hardware OpenVINO ---
    variante_modelo: Literal["n", "s"] = "s"
    ruta_modelo_personalizada: Path | None = None
    dispositivo: str = "GPU.0"
    performance_hint: Literal["LATENCY", "THROUGHPUT"] = "THROUGHPUT"
    num_infer_requests: int = 0

    # --- Parámetros de inferencia YOLO ---
    imgsz: int = 960
    conf_thres: float = 0.25
    iou_thres: float = 0.45
    max_det: int = 300

    # --- Parámetros de la cámara virtual de Unity ---
    unity_res_esperada: tuple[int, int] = (640, 640)
    fov_horizontal_deg: float = 30.0
    altura_default_m: float = 40.0
    convencion_ejes: ConvencionEjes = field(default_factory=ConvencionEjes)

    # --- Concurrencia de preprocesamiento en memoria ---
    max_workers_preproc: int = 4

    @property
    def ruta_modelo(self) -> Path:
        """
        Resuelve y devuelve la ruta a la carpeta del modelo OpenVINO seleccionado.

        Busca primero `VisDrone-{variante}_{imgsz}_openvino_model` (si existe para ese `imgsz`
        específico) y, en caso contrario, utiliza `VisDrone-{variante}_openvino_model`.

        Returns:
            Objeto `Path` apuntando al directorio que contiene los archivos `.xml` y `.bin`.
        """
        if self.ruta_modelo_personalizada is not None:
            return Path(self.ruta_modelo_personalizada)
        candidato_imgsz = DIR_MODELOS / f"VisDrone-{self.variante_modelo}_{self.imgsz}_openvino_model"
        if candidato_imgsz.exists():
            return candidato_imgsz
        return DIR_MODELOS / f"VisDrone-{self.variante_modelo}_openvino_model"


CONFIG_DEFAULT = ConfigDeteccion()

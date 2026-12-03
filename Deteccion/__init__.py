"""
Paquete `Deteccion`: librería en memoria de visión por computadora con OpenVINO
y proyección geométrica 2D -> 3D para el simulador de drones de búsqueda y rescate.

Ejemplo de uso desde el orquestador de AgentPy:
    ```python
    from Deteccion import ServicioDeteccion, ConfigDeteccion

    servicio = ServicioDeteccion(ConfigDeteccion(variante_modelo="s", dispositivo="GPU.0"))
    resultado = await servicio.procesar_mensaje(payload_unity)
    ```
"""

from .config import CONFIG_DEFAULT, ConfigDeteccion, ConvencionEjes, DIR_DETECCION, DIR_MODELOS
from .detector import (
    DeteccionImagen,
    Detector,
    InfoLetterbox,
    ResultadoInferencia,
    leer_imgsz_metadata,
    postprocesar_salida_yolo,
    preprocesar_letterbox,
)
from .proyeccion import bbox_a_mundo, calcular_huella_suelo
from .servicio import (
    ServicioDeteccion,
    ValidacionMensajeError,
    decodificar_y_preprocesar,
    validar_mensaje_entrada,
)

__all__ = [
    "CONFIG_DEFAULT",
    "ConfigDeteccion",
    "ConvencionEjes",
    "DIR_DETECCION",
    "DIR_MODELOS",
    "DeteccionImagen",
    "Detector",
    "InfoLetterbox",
    "ResultadoInferencia",
    "ServicioDeteccion",
    "ValidacionMensajeError",
    "bbox_a_mundo",
    "calcular_huella_suelo",
    "decodificar_y_preprocesar",
    "leer_imgsz_metadata",
    "postprocesar_salida_yolo",
    "preprocesar_letterbox",
    "validar_mensaje_entrada",
]

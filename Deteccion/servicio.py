"""
Módulo de alto nivel `ServicioDeteccion` para integrar la detección con OpenVINO
y la proyección geométrica 3D directamente en memoria dentro del orquestador de AgentPy.

Flujo en memoria (sin servidores WebSocket intermedios):
1. El orquestador recibe un payload de Unity (`frame_id`, `drone_id`, `pos`, `yaw`, `image`).
2. Llama a `await servicio.procesar_mensaje(payload)`.
3. El servicio decodifica el Base64/JPEG y aplica letterbox en un `ThreadPoolExecutor`.
4. Ejecuta la inferencia asíncrona paralela en `ov.AsyncInferQueue` (`Detector`).
5. Proyecta cada bounding box detectada al plano `(wx, wz)` del suelo de Unity (`bbox_a_mundo`).
6. Devuelve directamente el diccionario de resultados en memoria listo para `SearchModel`.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import cv2
import numpy as np

try:
    from .config import CONFIG_DEFAULT, ConfigDeteccion, DIR_DETECCION
    from .detector import Detector, InfoLetterbox, ResultadoInferencia, preprocesar_letterbox
    from .proyeccion import bbox_a_mundo
except ImportError:
    from config import CONFIG_DEFAULT, ConfigDeteccion, DIR_DETECCION
    from detector import Detector, InfoLetterbox, ResultadoInferencia, preprocesar_letterbox
    from proyeccion import bbox_a_mundo

logger = logging.getLogger("servicio_deteccion")


class ValidacionMensajeError(ValueError):
    """
    Excepción lanzada cuando el diccionario de entrada enviado por Unity no cumple
    con los campos obligatorios, tipos de datos o formato Base64/JPEG esperados.
    """


def decodificar_y_preprocesar(imagen_b64: str, imgsz: int) -> tuple[np.ndarray, InfoLetterbox]:
    """
    Decodifica una imagen JPEG/PNG codificada en Base64 y genera el tensor `[1, 3, imgsz, imgsz]`
    en `float32` con letterbox.

    Esta función está diseñada para ejecutarse en un hilo del `ThreadPoolExecutor`
    con el fin de no bloquear el event loop principal de `asyncio`.

    Args:
        imagen_b64: Cadena en formato Base64 que representa la imagen JPEG/PNG (con o sin prefijo `data:`).

        imgsz: Dimensión cuadrada de entrada requerida por el modelo OpenVINO (ej. 960).

    Returns:
        Tupla `(blob, info)` donde `blob` es el tensor `np.ndarray` de shape `(1, 3, imgsz, imgsz)`
        e `info` es la instancia de `InfoLetterbox` con las dimensiones originales y el padding aplicado.

    Raises:
        ValidacionMensajeError: Si la cadena Base64 es vacía, inválida o no puede decodificarse como imagen.
    """
    if not isinstance(imagen_b64, str) or not imagen_b64.strip():
        raise ValidacionMensajeError("El campo 'image' debe ser un string Base64 no vacío.")

    if "," in imagen_b64 and imagen_b64.strip().startswith("data:"):
        imagen_b64 = imagen_b64.split(",", 1)[1]

    try:
        bytes_img = base64.b64decode(imagen_b64, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValidacionMensajeError(f"Base64 inválido en 'image': {exc}") from exc

    if not bytes_img:
        raise ValidacionMensajeError("La imagen decodificada está vacía.")

    arr = np.frombuffer(bytes_img, dtype=np.uint8)
    frame_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame_bgr is None:
        raise ValidacionMensajeError("OpenCV no pudo decodificar la imagen JPEG/PNG.")

    return preprocesar_letterbox(frame_bgr, imgsz)


def validar_mensaje_entrada(payload: Any) -> tuple[int | str, str, list[float], float, str]:
    """
    Valida la estructura, presencia de llaves y tipos numéricos del mensaje de telemetría e imagen de Unity.

    Args:
        payload: Diccionario recibido desde Unity con las llaves `'frame_id'`, `'drone_id'`,
            `'pos'` (`[x, y, z]`), `'yaw'` e `'image'` (Base64).

    Returns:
        Tupla `(frame_id, drone_id, pos, yaw, image_b64)` con los tipos ya validados y normalizados.

    Raises:
        ValidacionMensajeError: Si `payload` no es un diccionario, faltan campos obligatorios
            o alguno de los valores tiene un tipo o rango inválido.
    """
    if not isinstance(payload, dict):
        raise ValidacionMensajeError("El mensaje de entrada debe ser un diccionario (objeto JSON).")

    faltantes = [c for c in ("frame_id", "drone_id", "pos", "yaw", "image") if c not in payload]
    if faltantes:
        raise ValidacionMensajeError(f"Faltan campos obligatorios: {faltantes}")

    frame_id = payload["frame_id"]
    if not isinstance(frame_id, (int, str)) or isinstance(frame_id, bool):
        raise ValidacionMensajeError("'frame_id' debe ser entero o string.")

    drone_id = str(payload["drone_id"]).strip()
    if not drone_id:
        raise ValidacionMensajeError("'drone_id' no puede estar vacío.")

    pos_raw = payload["pos"]
    if not isinstance(pos_raw, (list, tuple)) or len(pos_raw) != 3:
        raise ValidacionMensajeError("'pos' debe ser una lista de 3 números [x, y, z].")

    try:
        pos = [float(pos_raw[0]), float(pos_raw[1]), float(pos_raw[2])]
        yaw = float(payload["yaw"])
    except (TypeError, ValueError) as exc:
        raise ValidacionMensajeError("'pos' y 'yaw' deben ser valores numéricos.") from exc

    if not (all(math.isfinite(v) for v in pos) and math.isfinite(yaw)):
        raise ValidacionMensajeError("'pos' y 'yaw' deben ser números finitos.")

    if not isinstance(payload["image"], str):
        raise ValidacionMensajeError("'image' debe ser un string en Base64.")

    return frame_id, drone_id, pos, yaw, payload["image"]


class ServicioDeteccion:
    """
    Servicio de visión en memoria para detección de personas con OpenVINO y proyección al mundo 3D.

    Diseñado para ser instanciado e invocado directamente como librería por el orquestador de AgentPy,
    eliminando la necesidad de un servidor WebSocket intermedio entre visión y coordinación multiagente.
    """

    def __init__(self, config: ConfigDeteccion = CONFIG_DEFAULT, hacer_warmup: bool = True) -> None:
        """
        Inicializa el detector OpenVINO y el pool de hilos para decodificación de imágenes.

        Args:
            config: Configuración `ConfigDeteccion` del modelo, cámara y concurrencia.

            hacer_warmup: Si es `True`, compila y calienta el modelo OpenVINO al inicializar.
        """
        self.config = config
        self.detector = Detector(config=config, hacer_warmup=hacer_warmup)
        self.executor = ThreadPoolExecutor(
            max_workers=config.max_workers_preproc,
            thread_name_prefix="preproc_worker",
        )
        self._cerrado = False

    def _proyectar_detecciones(
        self,
        resultado: ResultadoInferencia,
        pos: list[float],
        yaw: float,
        drone_id: str,
        frame_id: int | str,
    ) -> list[dict[str, Any]]:
        """
        Convierte las bounding boxes normalizadas de `ResultadoInferencia` a coordenadas `(wx, wz)`
        del mundo de Unity utilizando la posición y orientación reales del dron.

        Args:
            resultado: Salida de inferencia devuelta por `Detector`.

            pos: Posición `[x, y, z]` del dron en metros, donde `pos[1]` es la altitud de vuelo.

            yaw: Orientación del dron en grados.

            drone_id: Identificador del dron para registro en logs.

            frame_id: Identificador del frame para registro en logs.

        Returns:
            Lista de diccionarios con formato `{"conf": float, "bbox": [x1, y1, x2, y2], "world_pos": [wx, wz]}`.
        """
        altura_vuelo = pos[1]
        if altura_vuelo <= 0.0:
            logger.warning(
                "[%s | frame=%s] Altura pos[1]=%.2fm <= 0; usando default=%.1fm.",
                drone_id,
                frame_id,
                altura_vuelo,
                self.config.altura_default_m,
            )
            pos_proyeccion = [pos[0], self.config.altura_default_m, pos[2]]
        else:
            pos_proyeccion = pos

        aspect_ratio = resultado.ancho_frame / float(resultado.alto_frame)
        detecciones_mundo: list[dict[str, Any]] = []

        for det in resultado.detecciones:
            wx, wz = bbox_a_mundo(
                bbox_norm=det.bbox,
                pos_dron=pos_proyeccion,
                yaw_deg=yaw,
                fov_horizontal_deg=self.config.fov_horizontal_deg,
                aspect_ratio=aspect_ratio,
                convencion=self.config.convencion_ejes,
            )
            detecciones_mundo.append(
                {
                    "conf": det.conf,
                    "bbox": det.bbox,
                    "world_pos": [round(wx, 3), round(wz, 3)],
                }
            )

        nota_escala = (
            f" (< imgsz {self.config.imgsz})"
            if (resultado.ancho_frame < self.config.imgsz or resultado.alto_frame < self.config.imgsz)
            else ""
        )
        logger.info(
            "dron=%s | frame=%s | res=%dx%d%s | detecciones=%d | inferencia=%.2f ms",
            drone_id,
            frame_id,
            resultado.ancho_frame,
            resultado.alto_frame,
            nota_escala,
            len(detecciones_mundo),
            resultado.inference_ms,
        )
        return detecciones_mundo

    async def procesar_mensaje(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Procesa de forma asíncrona un diccionario enviado por Unity (con imagen en Base64)
        y devuelve el resultado con las detecciones proyectadas a coordenadas del mundo.

        Si el mensaje es inválido o ocurre un error durante el procesamiento, captura la excepción
        y devuelve un diccionario con la llave `"error"` para no interrumpir el ciclo del orquestador.

        Args:
            payload: Diccionario con `'frame_id'`, `'drone_id'`, `'pos'`, `'yaw'` e `'image'` (Base64).

        Returns:
            Diccionario listo para `SearchModel.procesar_mensaje_deteccion()`:
            `{"frame_id", "drone_id", "pos", "yaw", "detections", "inference_ms"}`,
            o bien `{"error", "frame_id", "drone_id"}` si ocurrió un fallo de validación.
        """
        try:
            frame_id, drone_id, pos, yaw, imagen_b64 = validar_mensaje_entrada(payload)
            loop = asyncio.get_running_loop()

            # 1. Decodificar JPEG y aplicar letterbox en ThreadPoolExecutor
            blob, info = await loop.run_in_executor(
                self.executor,
                decodificar_y_preprocesar,
                imagen_b64,
                self.config.imgsz,
            )

            # 2. Inferencia paralela asíncrona en ov.AsyncInferQueue + NMS
            resultado: ResultadoInferencia = await self.detector.detectar_blob_async(
                blob=blob,
                info=info,
                drone_id=drone_id,
            )

            # 3. Proyección geométrica bbox -> mundo usando la altura real pos[1]
            detecciones_mundo = self._proyectar_detecciones(
                resultado=resultado,
                pos=pos,
                yaw=yaw,
                drone_id=drone_id,
                frame_id=frame_id,
            )

            return {
                "frame_id": frame_id,
                "drone_id": drone_id,
                "pos": pos,
                "yaw": yaw,
                "detections": detecciones_mundo,
                "inference_ms": resultado.inference_ms,
            }

        except ValidacionMensajeError as exc:
            fid = payload.get("frame_id") if isinstance(payload, dict) else None
            did = payload.get("drone_id") if isinstance(payload, dict) else None
            logger.warning("Mensaje inválido (dron=%s, frame=%s): %s", did, fid, exc)
            return {"error": str(exc), "frame_id": fid, "drone_id": did}
        except Exception as exc:
            fid = payload.get("frame_id") if isinstance(payload, dict) else None
            did = payload.get("drone_id") if isinstance(payload, dict) else None
            logger.exception("Error interno procesando frame (dron=%s, frame=%s)", did, fid)
            return {"error": f"Error interno: {exc}", "frame_id": fid, "drone_id": did}

    def procesar_frame_bgr(
        self,
        frame_bgr: np.ndarray,
        pos: list[float],
        yaw: float,
        drone_id: str = "dron_1",
        frame_id: int | str = 0,
    ) -> dict[str, Any]:
        """
        Procesa de forma síncrona una matriz BGR de OpenCV junto con la telemetría del dron
        y devuelve el mismo contrato de diccionario que `procesar_mensaje()`.

        Args:
            frame_bgr: Imagen BGR en formato `np.ndarray` de shape `(H, W, 3)`.

            pos: Lista `[x, y, z]` con las coordenadas del dron en metros.

            yaw: Orientación del dron en grados.

            drone_id: Identificador del dron.

            frame_id: Identificador numérico o texto del frame.

        Returns:
            Diccionario con `'frame_id'`, `'drone_id'`, `'pos'`, `'yaw'`, `'detections'` e `'inference_ms'`.
        """
        pos_limpia = [float(pos[0]), float(pos[1]), float(pos[2])]
        yaw_limpio = float(yaw)
        resultado = self.detector.detectar(frame_bgr=frame_bgr, drone_id=drone_id)
        detecciones_mundo = self._proyectar_detecciones(
            resultado=resultado,
            pos=pos_limpia,
            yaw=yaw_limpio,
            drone_id=drone_id,
            frame_id=frame_id,
        )
        return {
            "frame_id": frame_id,
            "drone_id": drone_id,
            "pos": pos_limpia,
            "yaw": yaw_limpio,
            "detections": detecciones_mundo,
            "inference_ms": resultado.inference_ms,
        }

    def cerrar(self) -> None:
        """
        Libera limpiamente el `ThreadPoolExecutor` utilizado para la decodificación y preprocesamiento.
        """
        if not self._cerrado:
            self._cerrado = True
            self.executor.shutdown(wait=True)
            logger.info("ServicioDeteccion cerrado limpiamente.")

    def __enter__(self) -> ServicioDeteccion:
        """Permite usar `ServicioDeteccion` dentro de un bloque `with` síncrono."""
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Cierra los recursos del servicio al salir de un bloque `with` síncrono."""
        self.cerrar()

    async def __aenter__(self) -> ServicioDeteccion:
        """Permite usar `ServicioDeteccion` dentro de un bloque `async with`."""
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Cierra los recursos del servicio al salir de un bloque `async with`."""
        self.cerrar()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    ruta_prueba = DIR_DETECCION / "test_ov.jpg"
    imagen = cv2.imread(str(ruta_prueba))
    with ServicioDeteccion(CONFIG_DEFAULT) as servicio:
        salida = servicio.procesar_frame_bgr(
            frame_bgr=imagen,
            pos=[0.0, 40.0, 0.0],
            yaw=0.0,
            drone_id="dron_1",
            frame_id=1,
        )
        print(
            f"ServicioDeteccion en memoria OK | Detecciones: {len(salida['detections'])} | "
            f"Inferencia: {salida['inference_ms']} ms"
        )
        for idx, d in enumerate(salida["detections"][:3], 1):
            print(f"  #{idx}: conf={d['conf']}, bbox={d['bbox']}, world_pos={d['world_pos']}")

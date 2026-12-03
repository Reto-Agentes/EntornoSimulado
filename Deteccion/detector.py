"""
Módulo Detector implementado 100% con OpenVINO nativo (sin cargar PyTorch ni Ultralytics en inferencia).
Soporta:
- Modo síncrono: detector.detectar(frame_bgr) -> para pruebas locales o scripts simples.
- Modo asíncrono paralelo: await detector.detectar_blob_async(blob, info) -> usa ov.AsyncInferQueue
  con callbacks enlazados a asyncio.Future para procesar varios drones en paralelo en C++.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import openvino as ov

try:
    from .config import CONFIG_DEFAULT, ConfigDeteccion, DIR_DETECCION
except ImportError:
    from config import CONFIG_DEFAULT, ConfigDeteccion, DIR_DETECCION

logger = logging.getLogger("detector_sar")


@dataclass
class DeteccionImagen:
    """
    Representa una persona detectada con su bounding box normalizada en rango [0.0, 1.0] (formato xyxy).

    Attributes:
        conf: Nivel de confianza de la detección en el rango [0.0, 1.0].
        bbox: Lista `[x1, y1, x2, y2]` con las coordenadas normalizadas respecto al frame de entrada.
    """

    conf: float
    bbox: list[float]


@dataclass
class ResultadoInferencia:
    """
    Resultado completo devuelto por el detector tras ejecutar la inferencia y el NMS.

    Attributes:
        detecciones: Lista de objetos `DeteccionImagen` filtrados por confianza y NMS.

        inference_ms: Tiempo total de inferencia y postprocesamiento en milisegundos.

        ancho_frame: Ancho en píxeles de la imagen original antes del letterbox.

        alto_frame: Alto en píxeles de la imagen original antes del letterbox.
    """

    detecciones: list[DeteccionImagen]
    inference_ms: float
    ancho_frame: int
    alto_frame: int


@dataclass
class InfoLetterbox:
    """
    Metadatos geométricos del letterbox utilizados para reescalar las cajas predichas al frame original.

    Attributes:
        ancho_orig: Ancho original de la imagen de entrada en píxeles.

        alto_orig: Alto original de la imagen de entrada en píxeles.

        ratio: Factor de escala aplicado para ajustar la imagen a `imgsz`.

        pad_left: Píxeles de relleno (padding) agregados en el borde izquierdo.

        pad_top: Píxeles de relleno (padding) agregados en el borde superior.
    """

    ancho_orig: int
    alto_orig: int
    ratio: float
    pad_left: int
    pad_top: int


def leer_imgsz_metadata(carpeta_modelo: Path) -> list[int] | None:
    """
    Lee el campo `imgsz` del archivo `metadata.yaml` sin requerir PyYAML ni Ultralytics instalados.

    Soporta tanto el formato de lista YAML (`imgsz:\\n- 960\\n- 960`) como el formato inline
    (`imgsz: [960, 960]` o `imgsz: 960`).

    Args:
        carpeta_modelo: Ruta al directorio del modelo exportado a OpenVINO.

    Returns:
        Lista `[alto, ancho]` en píxeles si se encontró `metadata.yaml` con `imgsz`, o `None` en caso contrario.
    """
    ruta_meta = carpeta_modelo / "metadata.yaml"
    if not ruta_meta.exists():
        logger.warning("No se encontró metadata.yaml en %s", carpeta_modelo)
        return None

    texto = ruta_meta.read_text(encoding="utf-8")

    # Caso 1: imgsz:\n- 960\n- 960
    m_lista = re.search(r"imgsz:\s*\n\s*-\s*(\d+)\s*\n\s*-\s*(\d+)", texto)
    if m_lista:
        return [int(m_lista.group(1)), int(m_lista.group(2))]

    # Caso 2: imgsz: [960, 960] o imgsz: 960
    m_inline = re.search(r"imgsz:\s*\[?\s*(\d+)(?:\s*,\s*(\d+))?\s*\]?", texto)
    if m_inline:
        h = int(m_inline.group(1))
        w = int(m_inline.group(2)) if m_inline.group(2) else h
        return [h, w]

    return None


def preprocesar_letterbox(frame_bgr: np.ndarray, imgsz: int) -> tuple[np.ndarray, InfoLetterbox]:
    """
    Aplica redimensionamiento con letterbox a `(imgsz x imgsz)` conservando la relación de aspecto,
    convierte de BGR a RGB, transpone de HWC a BCHW y normaliza los valores a `float32` en `[0.0, 1.0]`.

    Args:
        frame_bgr: Imagen de entrada en formato BGR de OpenCV con shape `(H, W, 3)`.

        imgsz: Dimensión cuadrada objetivo exigida por el modelo OpenVINO (ej. 960).

    Returns:
        Tupla `(blob, info)` donde `blob` es un tensor `np.ndarray` de shape `(1, 3, imgsz, imgsz)`
        y `info` contiene los parámetros `InfoLetterbox` para revertir la transformación.

    Raises:
        ValueError: Si `frame_bgr` es `None` o no tiene 3 dimensiones con 3 canales de color.
    """
    if frame_bgr is None or frame_bgr.ndim != 3 or frame_bgr.shape[2] != 3:
        raise ValueError("El frame debe ser una imagen BGR válida de 3 canales (H, W, 3).")

    h0, w0 = int(frame_bgr.shape[0]), int(frame_bgr.shape[1])
    r = min(imgsz / float(h0), imgsz / float(w0))
    new_w, new_h = int(round(w0 * r)), int(round(h0 * r))

    if (w0, h0) != (new_w, new_h):
        interp = cv2.INTER_AREA if r < 1.0 else cv2.INTER_LINEAR
        im = cv2.resize(frame_bgr, (new_w, new_h), interpolation=interp)
    else:
        im = frame_bgr

    dw = (imgsz - new_w) / 2.0
    dh = (imgsz - new_h) / 2.0
    top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
    left, right = int(round(dw - 0.1)), int(round(dw + 0.1))

    if top > 0 or bottom > 0 or left > 0 or right > 0:
        im = cv2.copyMakeBorder(im, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114))

    # BGR -> RGB y HWC -> CHW
    im_rgb_chw = im[..., ::-1].transpose(2, 0, 1)
    blob = np.ascontiguousarray(im_rgb_chw, dtype=np.float32) * (1.0 / 255.0)
    blob = blob[np.newaxis, ...]  # Shape: (1, 3, imgsz, imgsz)

    info = InfoLetterbox(
        ancho_orig=w0,
        alto_orig=h0,
        ratio=r,
        pad_left=left,
        pad_top=top,
    )
    return blob, info


def postprocesar_salida_yolo(
    salida_raw: np.ndarray,
    info: InfoLetterbox,
    conf_thres: float,
    iou_thres: float,
    max_det: int = 300,
) -> list[DeteccionImagen]:
    """
    Decodifica el tensor crudo de salida de YOLO26 (shape `[1, 5, N]` para 1 clase 'persona'),
    filtra por confianza, aplica Non-Maximum Suppression (NMS) y proyecta las cajas resultantes
    a coordenadas normalizadas `[x1, y1, x2, y2]` en `[0.0, 1.0]` respecto al frame original.

    Args:
        salida_raw: Tensor de salida del modelo OpenVINO con shape `(1, 5, N)` o `(5, N)`.

        info: Metadatos `InfoLetterbox` del frame preprocesado para descontar el padding.

        conf_thres: Umbral mínimo de confianza para considerar una predicción.

        iou_thres: Umbral de Intersección sobre Unión (IoU) para descartar cajas solapadas en NMS.

        max_det: Cantidad máxima de detecciones a conservar ordenadas por mayor confianza.

    Returns:
        Lista de objetos `DeteccionImagen` ordenados de mayor a menor confianza.
    """
    # salida_raw tiene shape (1, 5, 18900) -> tomamos (5, 18900)
    preds = salida_raw[0] if salida_raw.ndim == 3 else salida_raw
    confs = preds[4]

    mascara = confs >= conf_thres
    if not np.any(mascara):
        return []

    cajas_xywh = preds[:4, mascara].T  # Shape: (M, 4) con [cx, cy, w, h] en escala imgsz
    scores = confs[mascara]

    # cv2.dnn.NMSBoxes espera [x_top_left, y_top_left, w, h]
    cajas_tlwh = np.empty_like(cajas_xywh)
    cajas_tlwh[:, 0] = cajas_xywh[:, 0] - cajas_xywh[:, 2] * 0.5
    cajas_tlwh[:, 1] = cajas_xywh[:, 1] - cajas_xywh[:, 3] * 0.5
    cajas_tlwh[:, 2] = cajas_xywh[:, 2]
    cajas_tlwh[:, 3] = cajas_xywh[:, 3]

    indices = cv2.dnn.NMSBoxes(
        bboxes=cajas_tlwh.tolist(),
        scores=scores.tolist(),
        score_threshold=conf_thres,
        nms_threshold=iou_thres,
    )

    if len(indices) == 0:
        return []

    indices_flat = np.array(indices).flatten()
    # Ordenar de mayor a menor confianza y limitar a max_det después de NMS
    indices_flat = indices_flat[np.argsort(-scores[indices_flat])][:max_det]

    detecciones: list[DeteccionImagen] = []
    inv_r_w = 1.0 / (info.ratio * info.ancho_orig)
    inv_r_h = 1.0 / (info.ratio * info.alto_orig)

    for idx in indices_flat:
        x_tl, y_tl, w_box, h_box = cajas_tlwh[idx]
        # Quitar padding del letterbox y normalizar a [0, 1] respecto a (ancho_orig, alto_orig)
        x1 = float(np.clip((x_tl - info.pad_left) * inv_r_w, 0.0, 1.0))
        y1 = float(np.clip((y_tl - info.pad_top) * inv_r_h, 0.0, 1.0))
        x2 = float(np.clip((x_tl + w_box - info.pad_left) * inv_r_w, 0.0, 1.0))
        y2 = float(np.clip((y_tl + h_box - info.pad_top) * inv_r_h, 0.0, 1.0))

        detecciones.append(
            DeteccionImagen(
                conf=round(float(scores[idx]), 4),
                bbox=[round(x1, 5), round(y1, 5), round(x2, 5), round(y2, 5)],
            )
        )

    return detecciones


class Detector:
    """
    Detector de personas basado directamente en OpenVINO Runtime (`ov.Core` + `ov.AsyncInferQueue`).

    Permite tanto ejecución síncrona (`detectar()`) como inferencia asíncrona paralela no bloqueante
    para múltiples drones (`await detectar_blob_async()`).
    """

    def __init__(self, config: ConfigDeteccion = CONFIG_DEFAULT, hacer_warmup: bool = True) -> None:
        """
        Inicializa el motor OpenVINO, compila el modelo `.xml` y prepara la cola `ov.AsyncInferQueue`.

        Args:
            config: Instancia de `ConfigDeteccion` con parámetros de modelo, dispositivo e inferencia.

            hacer_warmup: Si es `True`, ejecuta una inferencia en frío con un tensor vacío para
                precompilar los kernels del dispositivo antes del primer frame real.

        Raises:
            FileNotFoundError: Si no existe la carpeta del modelo o el archivo `.xml` dentro de ella.
        """
        self.config = config
        self.carpeta_modelo = Path(config.ruta_modelo).resolve()
        if not self.carpeta_modelo.exists():
            raise FileNotFoundError(f"No existe la carpeta del modelo OpenVINO: {self.carpeta_modelo}")

        archivos_xml = list(self.carpeta_modelo.glob("*.xml"))
        if not archivos_xml:
            raise FileNotFoundError(f"No se encontró archivo .xml dentro de {self.carpeta_modelo}")
        self.ruta_xml = archivos_xml[0]

        self._resoluciones_advertidas: set[tuple[int, int]] = set()

        # 1. Verificar metadata.yaml
        self._verificar_imgsz_metadata()

        # 2. Inicializar OpenVINO Core y validar dispositivo disponible
        self.core = ov.Core()
        self.dispositivo = self._seleccionar_dispositivo(config.dispositivo)

        # 3. Compilar modelo directamente con OpenVINO
        ov_config = {"PERFORMANCE_HINT": config.performance_hint}
        logger.info(
            "Compilando '%s' en OpenVINO (dispositivo='%s', PERFORMANCE_HINT='%s', imgsz=%d)...",
            self.ruta_xml.name,
            self.dispositivo,
            config.performance_hint,
            config.imgsz,
        )
        self.compiled_model = self.core.compile_model(
            model=str(self.ruta_xml),
            device_name=self.dispositivo,
            config=ov_config,
        )

        # 4. Crear cola asíncrona ov.AsyncInferQueue para paralelismo multi-dron
        # Si num_infer_requests == 0, OpenVINO asigna automáticamente OPTIMAL_NUMBER_OF_INFER_REQUESTS
        self.queue = ov.AsyncInferQueue(self.compiled_model, jobs=config.num_infer_requests)
        self.queue.set_callback(self._callback_inferencia)
        self.num_slots = len(self.queue)

        # Crear también un InferRequest dedicado para llamadas síncronas simples (detectar())
        self._sync_request = self.compiled_model.create_infer_request()

        # Semáforo asíncrono inicializado perezosamente en el event loop para que queue.start_async()
        # jamás bloquee el hilo de asyncio cuando haya más drones que slots en la cola
        self._semaforo_async: asyncio.Semaphore | None = None

        dispositivos_ejecucion = self.compiled_model.get_property("EXECUTION_DEVICES")
        logger.info(
            "Modelo compilado en %s | AsyncInferQueue lista con %d slots paralelos.",
            dispositivos_ejecucion,
            self.num_slots,
        )

        if hacer_warmup:
            self._warmup()

    def _verificar_imgsz_metadata(self) -> None:
        """
        Compara la resolución `imgsz` registrada en `metadata.yaml` con `self.config.imgsz`
        y emite una advertencia en el log si no coinciden.
        """
        imgsz_meta = leer_imgsz_metadata(self.carpeta_modelo)
        if imgsz_meta is None:
            return
        alto_m, ancho_m = imgsz_meta[0], imgsz_meta[1]
        if alto_m != self.config.imgsz or ancho_m != self.config.imgsz:
            logger.warning(
                "ATENCIÓN: metadata.yaml indica imgsz=[%d, %d], pero config.imgsz=%d. "
                "Debes reexportar el modelo con: model.export(format='openvino', imgsz=%d, half=True)",
                alto_m,
                ancho_m,
                self.config.imgsz,
                self.config.imgsz,
            )
        else:
            logger.info("metadata.yaml verificado: imgsz=[%d, %d] coincide con config.", alto_m, ancho_m)

    def _seleccionar_dispositivo(self, solicitado: str) -> str:
        """
        Verifica que el dispositivo solicitado exista en `ov.Core().available_devices` y,
        en caso de no encontrarse disponible, selecciona automáticamente un dispositivo de respaldo.

        Args:
            solicitado: Nombre del dispositivo deseado (ej. `'GPU.0'`, `'CPU'`, `'NPU'`, `'AUTO'`).

        Returns:
            Nombre del dispositivo validado que se pasará a `compile_model`.
        """
        dev = solicitado.strip().upper()
        disponibles = self.core.available_devices
        if dev == "AUTO" or dev in disponibles:
            return dev
        # Si pidió "GPU" genérico y el sistema reporta "GPU.0", OpenVINO acepta "GPU" directamente
        if dev == "GPU" and any(d.startswith("GPU") for d in disponibles):
            return "GPU"
        fallback = "AUTO" if len(disponibles) > 1 else "CPU"
        logger.warning(
            "Dispositivo OpenVINO '%s' no disponible (detectados: %s). Usando '%s'.",
            dev,
            disponibles,
            fallback,
        )
        return fallback

    @staticmethod
    def _callback_inferencia(infer_request: ov.InferRequest, userdata: tuple) -> None:
        """
        Callback ejecutado por un hilo C++ de OpenVINO al finalizar un trabajo de `AsyncInferQueue`.

        Copia el tensor de salida (ya que el buffer del `InferRequest` se reutilizará en el siguiente frame)
        y resuelve el `asyncio.Future` asociado al dron de manera thread-safe mediante `call_soon_threadsafe`.

        Args:
            infer_request: Instancia de `ov.InferRequest` que acaba de completar la inferencia.

            userdata: Tupla `(loop, future, t_inicio)` asociada a la petición asíncrona.
        """
        loop, future, t_inicio = userdata
        try:
            salida_copia = infer_request.get_output_tensor(0).data.copy()
            dt_ms = (time.perf_counter() - t_inicio) * 1000.0
            loop.call_soon_threadsafe(future.set_result, (salida_copia, dt_ms))
        except Exception as exc:
            loop.call_soon_threadsafe(future.set_exception, exc)

    def _warmup(self) -> None:
        """
        Ejecuta una inferencia de calentamiento con un tensor de ceros para inicializar los kernels de OpenVINO.
        """
        t0 = time.perf_counter()
        dummy = np.zeros((1, 3, self.config.imgsz, self.config.imgsz), dtype=np.float32)
        self._sync_request.infer(dummy)
        logger.info("Warmup OpenVINO completado en %.1f ms.", (time.perf_counter() - t0) * 1000.0)

    def _advertir_si_resolucion_menor(self, ancho: int, alto: int, drone_id: str) -> None:
        """
        Registra una advertencia única por resolución si el frame recibido es menor que el `imgsz` del modelo.

        Args:
            ancho: Ancho original del frame recibido en píxeles.

            alto: Alto original del frame recibido en píxeles.

            drone_id: Identificador del dron emisor del frame.
        """
        if ancho < self.config.imgsz or alto < self.config.imgsz:
            dims = (ancho, alto)
            if dims not in self._resoluciones_advertidas:
                self._resoluciones_advertidas.add(dims)
                logger.warning(
                    "[%s] Frame de entrada (%dx%d) es menor que imgsz=%dx%d del modelo. "
                    "El letterbox reescalará hacia arriba, pero esto no agrega detalle óptico.",
                    drone_id,
                    ancho,
                    alto,
                    self.config.imgsz,
                    self.config.imgsz,
                )

    def detectar(self, frame_bgr: np.ndarray, drone_id: str = "local") -> ResultadoInferencia:
        """
        Ejecuta el flujo completo de preprocesamiento, inferencia y NMS de forma síncrona sobre una imagen BGR.

        Args:
            frame_bgr: Imagen BGR en formato `np.ndarray` de shape `(H, W, 3)`.

            drone_id: Identificador opcional del dron para trazabilidad en logs.

        Returns:
            Instancia de `ResultadoInferencia` con la lista de detecciones normalizadas y el tiempo en ms.
        """
        t0 = time.perf_counter()
        blob, info = preprocesar_letterbox(frame_bgr, self.config.imgsz)
        self._advertir_si_resolucion_menor(info.ancho_orig, info.alto_orig, drone_id)

        salida_raw = self._sync_request.infer(blob)[0]
        detecciones = postprocesar_salida_yolo(
            salida_raw=salida_raw,
            info=info,
            conf_thres=self.config.conf_thres,
            iou_thres=self.config.iou_thres,
            max_det=self.config.max_det,
        )
        inference_ms = (time.perf_counter() - t0) * 1000.0

        return ResultadoInferencia(
            detecciones=detecciones,
            inference_ms=round(inference_ms, 2),
            ancho_frame=info.ancho_orig,
            alto_frame=info.alto_orig,
        )

    async def detectar_blob_async(
        self,
        blob: np.ndarray,
        info: InfoLetterbox,
        drone_id: str = "dron",
    ) -> ResultadoInferencia:
        """
        Encola un tensor preprocesado en `ov.AsyncInferQueue` sin bloquear el event loop de `asyncio`.

        Permite que múltiples drones ejecuten inferencia simultáneamente en los streams nativos de OpenVINO
        y aplica NMS una vez que el hilo C++ resuelve el `Future`.

        Args:
            blob: Tensor `float32` con letterbox de shape `(1, 3, imgsz, imgsz)`.

            info: Metadatos `InfoLetterbox` correspondientes al frame original.

            drone_id: Identificador del dron emisor del frame.

        Returns:
            Instancia de `ResultadoInferencia` con las detecciones filtradas y el tiempo de inferencia en ms.
        """
        self._advertir_si_resolucion_menor(info.ancho_orig, info.alto_orig, drone_id)

        if self._semaforo_async is None:
            self._semaforo_async = asyncio.Semaphore(self.num_slots)

        loop = asyncio.get_running_loop()
        future: asyncio.Future[tuple[np.ndarray, float]] = loop.create_future()

        # El semáforo garantiza que haya al menos 1 InferRequest libre en la cola antes de llamar
        # a start_async(), evitando que start_async() bloquee el event loop esperando un slot C++.
        async with self._semaforo_async:
            t0 = time.perf_counter()
            self.queue.start_async(blob, userdata=(loop, future, t0))
            salida_raw, infer_ms = await future

        t_post = time.perf_counter()
        detecciones = postprocesar_salida_yolo(
            salida_raw=salida_raw,
            info=info,
            conf_thres=self.config.conf_thres,
            iou_thres=self.config.iou_thres,
            max_det=self.config.max_det,
        )
        total_ms = infer_ms + (time.perf_counter() - t_post) * 1000.0

        return ResultadoInferencia(
            detecciones=detecciones,
            inference_ms=round(total_ms, 2),
            ancho_frame=info.ancho_orig,
            alto_frame=info.alto_orig,
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    frame = cv2.imread(str(DIR_DETECCION / "test_ov.jpg"))
    det = Detector(CONFIG_DEFAULT)
    res = det.detectar(frame, drone_id="prueba_nativa")
    print(
        f"OpenVINO Nativo OK | Frame: {res.ancho_frame}x{res.alto_frame} | "
        f"Personas detectadas: {len(res.detecciones)} | Tiempo: {res.inference_ms:.2f} ms"
    )
    for i, d in enumerate(res.detecciones[:5], 1):
        print(f"  #{i}: conf={d.conf:.2f}, bbox={d.bbox}")

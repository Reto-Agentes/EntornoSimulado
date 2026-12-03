"""
Script de prueba que verifica el funcionamiento en memoria de la librería `Deteccion`
(`ServicioDeteccion`) sin necesidad de levantar servidores WebSocket intermedios.

Flujo simulado:
1. Instancia `ServicioDeteccion` directamente como lo hará el orquestador de AgentPy.
2. Simula 2 drones de Unity enviando en paralelo:
   - Un frame real reescalado a 640x640 con personas.
   - Un frame vacío (sin personas) para verificar que devuelve `detections: []`.
3. Envía un diccionario con campos faltantes para comprobar que el servicio reporta el error sin lanzar excepciones no controladas.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import logging
from typing import Any

import cv2
import numpy as np

try:
    from .config import CONFIG_DEFAULT, ConfigDeteccion, DIR_DETECCION
    from .servicio import ServicioDeteccion
except ImportError:
    from config import CONFIG_DEFAULT, ConfigDeteccion, DIR_DETECCION
    from servicio import ServicioDeteccion


def cargar_frame_prueba(resolucion: tuple[int, int] = (640, 640)) -> np.ndarray:
    """
    Busca una imagen aérea de prueba en el dataset `VisDrone_1Clase` o `test_ov.jpg`
    y la redimensiona a la resolución simulada de Unity.

    Args:
        resolucion: Tupla `(ancho, alto)` en píxeles a la que se redimensionará la imagen.

    Returns:
        Matriz `np.ndarray` BGR con las dimensiones especificadas.
    """
    candidatos = [
        DIR_DETECCION / "Entrenamiento" / "VisDrone_1Clase" / "images" / "test" / "9999938_00000_d_0000077.jpg",
        DIR_DETECCION / "test_ov.jpg",
    ]
    for ruta in candidatos:
        if ruta.exists():
            img = cv2.imread(str(ruta))
            if img is not None:
                print(
                    f"Usando imagen de prueba: {ruta.name} "
                    f"(original {img.shape[1]}x{img.shape[0]} -> {resolucion[0]}x{resolucion[1]})"
                )
                return cv2.resize(img, resolucion, interpolation=cv2.INTER_AREA)

    print("Aviso: No se encontró imagen en disco, generando imagen sintética.")
    return np.zeros((resolucion[1], resolucion[0], 3), dtype=np.uint8)


def frame_a_base64_jpeg(frame_bgr: np.ndarray, calidad_jpeg: int = 85) -> str:
    """
    Codifica un frame BGR de OpenCV a JPEG en texto Base64 tal como lo envía Unity.

    Args:
        frame_bgr: Imagen en formato BGR (`np.ndarray`).
        calidad_jpeg: Nivel de calidad de compresión JPEG entre 1 y 100.

    Returns:
        Cadena ASCII con la imagen JPEG codificada en Base64.

    Raises:
        RuntimeError: Si OpenCV falla al codificar el buffer JPEG.
    """
    ok, buffer = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), calidad_jpeg])
    if not ok:
        raise RuntimeError("Error al codificar frame a JPEG.")
    return base64.b64encode(buffer.tobytes()).decode("ascii")


def imprimir_resultado_agentpy(resp: dict[str, Any]) -> None:
    """
    Imprime en consola el diccionario que recibe AgentPy después de invocar `servicio.procesar_mensaje()`.

    Args:
        resp: Diccionario devuelto por `ServicioDeteccion.procesar_mensaje()`.
    """
    if "error" in resp:
        print(f"\n[AgentPy recibió aviso de error] {resp}")
        return

    dets = resp.get("detections", [])
    print(
        f"\n[Resultado para AgentPy | {resp.get('drone_id')} | Frame {resp.get('frame_id')}] "
        f"pos={resp.get('pos')} yaw={resp.get('yaw')}° | "
        f"Detecciones: {len(dets)} | Inferencia: {resp.get('inference_ms')} ms"
    )
    for i, d in enumerate(dets[:3], 1):
        print(f"   Detección #{i}: conf={d['conf']}, bbox={d['bbox']}, world_pos={d['world_pos']}")
    if len(dets) > 3:
        print(f"   ... y {len(dets) - 3} detecciones más.")
    if not dets:
        print("   -> Zona marcada como explorada sin víctimas (detections=[]).")


async def simular_dron_en_memoria(
    servicio: ServicioDeteccion,
    drone_id: str,
    b64_con_personas: str,
    b64_vacio: str,
    pos_inicial: list[float],
    yaw: float,
) -> list[dict[str, Any]]:
    """
    Simula el procesamiento asíncrono en memoria de 2 frames consecutivos de un dron de Unity.

    Args:
        servicio: Instancia activa de `ServicioDeteccion`.
        drone_id: Identificador del dron simulado (ej. `'dron_1'`).
        b64_con_personas: Imagen aérea con personas codificada en Base64.
        b64_vacio: Imagen sin personas codificada en Base64.
        pos_inicial: Posición `[x, y, z]` del primer frame en metros.
        yaw: Orientación inicial del dron en grados.

    Returns:
        Lista con los dos diccionarios de respuesta producidos por `ServicioDeteccion`.
    """
    msg1 = {
        "frame_id": 101,
        "drone_id": drone_id,
        "pos": pos_inicial,
        "yaw": yaw,
        "image": b64_con_personas,
    }
    res1 = await servicio.procesar_mensaje(msg1)

    msg2 = {
        "frame_id": 102,
        "drone_id": drone_id,
        "pos": [pos_inicial[0] + 15.0, pos_inicial[1], pos_inicial[2] + 10.0],
        "yaw": (yaw + 45.0) % 360.0,
        "image": b64_vacio,
    }
    res2 = await servicio.procesar_mensaje(msg2)
    return [res1, res2]


async def probar_manejo_errores(servicio: ServicioDeteccion) -> dict[str, Any]:
    """
    Envía un payload con campos faltantes a `servicio.procesar_mensaje()` para verificar
    que devuelve un diccionario con llave `'error'` sin lanzar una excepción no controlada.

    Args:
        servicio: Instancia activa de `ServicioDeteccion`.

    Returns:
        Diccionario de error devuelto por el servicio.
    """
    mensaje_invalido = {"frame_id": 999, "drone_id": "dron_erroneo"}
    return await servicio.procesar_mensaje(mensaje_invalido)


async def main() -> None:
    """
    Ejecuta la prueba integral en memoria del módulo `ServicioDeteccion` con múltiples drones en paralelo.
    """
    parser = argparse.ArgumentParser(description="Prueba integral en memoria de la librería ServicioDeteccion")
    parser.add_argument(
        "--modelo",
        choices=["n", "s"],
        default=CONFIG_DEFAULT.variante_modelo,
        help="Variante VisDrone: n o s",
    )
    parser.add_argument(
        "--dispositivo",
        default=CONFIG_DEFAULT.dispositivo,
        help="Dispositivo OpenVINO: CPU, GPU, GPU.0, NPU o AUTO",
    )
    parser.add_argument("--res", type=int, default=640, help="Resolución cuadrada simulada de Unity (640 o 960)")
    args = parser.parse_args()

    config = ConfigDeteccion(
        variante_modelo=args.modelo,
        dispositivo=args.dispositivo,
    )

    frame_personas = cargar_frame_prueba((args.res, args.res))
    frame_vacio = np.full((args.res, args.res, 3), 110, dtype=np.uint8)

    b64_personas = frame_a_base64_jpeg(frame_personas)
    b64_vacio = frame_a_base64_jpeg(frame_vacio)

    async with ServicioDeteccion(config) as servicio:
        print("Procesando frames de 2 drones en paralelo directamente en memoria...")
        lote_dron1, lote_dron2, res_error = await asyncio.gather(
            simular_dron_en_memoria(
                servicio,
                "dron_1",
                b64_personas,
                b64_vacio,
                pos_inicial=[0.0, 40.0, 0.0],
                yaw=0.0,
            ),
            simular_dron_en_memoria(
                servicio,
                "dron_2",
                b64_personas,
                b64_vacio,
                pos_inicial=[100.0, 50.0, -30.0],
                yaw=90.0,
            ),
            probar_manejo_errores(servicio),
        )

        for resp in (*lote_dron1, *lote_dron2, res_error):
            imprimir_resultado_agentpy(resp)

    print("\n=== Prueba en memoria de la librería Deteccion finalizada con éxito ===")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    asyncio.run(main())

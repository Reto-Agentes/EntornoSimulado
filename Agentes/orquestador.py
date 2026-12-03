
"""
Orquestador WebSocket para AgentPy (Swarm):
1. Recibe frames y telemetría de Unity en ws://0.0.0.0:8766.
2. Procesa cada frame con el servicio de detección en memoria.
3. Envía rutas y actualizaciones de misión a Unity por la misma conexión.
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
from typing import Any

import websockets
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from Deteccion import ServicioDeteccion
from .search_model import SearchModel

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("orquestador_swarm")


class OrquestadorSwarm:
    def __init__(
        self,
        host_unity: str = "0.0.0.0",
        puerto_unity: int = 8766,
        parametros_mapa: dict[str, Any] | None = None,
    ) -> None:
        self.host_unity = host_unity
        self.puerto_unity = puerto_unity

        # Inicializar el modelo de AgentPy con las dimensiones del escenario
        params = parametros_mapa or {
            "x_min": 10.0,
            "x_max": 290.0,
            "z_min": 10.0,
            "z_max": 290.0,
            "altura": 40.0,
            "fov": 30.0,
        }
        self.modelo = SearchModel(params)
        self.modelo.setup()

        self.clientes_unity: set[ServerConnection] = set()
        self.servicio_deteccion: ServicioDeteccion | None = None

    def construir_mensaje_rutas_iniciales(self) -> dict[str, Any]:
        """Genera el payload inicial con los waypoints de los 3 drones para Unity."""
        drones_payload = []
        for drone_id, agente in self.modelo.drones.items():
            drones_payload.append(
                {
                    "drone_id": drone_id,
                    "accion": agente.estado,
                    "altitud": self.modelo.altura,
                    "distancia_captura": self.modelo.distancia_captura,
                    "waypoints": [{"x": wp[0], "z": wp[1]} for wp in agente.waypoints],
                }
            )

        return {
            "tipo": "ASIGNAR_RUTA",
            "drones": drones_payload,
        }

    async def enviar_a_unity(self, payload: dict[str, Any]) -> None:
        """Envía un comando JSON a todas las instancias de Unity conectadas al puerto 8766."""
        if not self.clientes_unity:
            logger.warning(
                "Comando listo (%s), pero Unity aún no está conectado al puerto %d.",
                payload.get("tipo"),
                self.puerto_unity,
            )
            return

        mensaje_json = json.dumps(payload)
        websockets.broadcast(self.clientes_unity, mensaje_json)
        logger.info("Enviado a Unity: %s", mensaje_json)

    async def manejar_cliente_unity(self, websocket: ServerConnection) -> None:
        """Gestiona la conexión entrante desde Unity en el puerto 8766."""
        remoto = websocket.remote_address
        self.clientes_unity.add(websocket)
        logger.info("[UNITY-CTRL] Conectado desde %s (activos: %d)", remoto, len(self.clientes_unity))

        try:
            # En cuanto Unity se conecta, le mandamos sus franjas y waypoints
            rutas_msg = self.construir_mensaje_rutas_iniciales()
            await websocket.send(json.dumps(rutas_msg))
            logger.info(
                "[UNITY-CTRL] Rutas iniciales enviadas (%d drones, captura cada %.2fm).",
                len(rutas_msg["drones"]),
                self.modelo.distancia_captura,
            )

            # Unity envía los frames y la telemetría por esta misma conexión.
            async for mensaje_raw in websocket:
                try:
                    payload = json.loads(mensaje_raw)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    logger.warning("[UNITY-CTRL] Mensaje JSON inválido desde %s: %s", remoto, exc)
                    continue

                if not isinstance(payload, dict):
                    logger.warning("[UNITY-CTRL] Se esperaba un objeto JSON desde %s.", remoto)
                    continue

                await self.procesar_frame_unity(payload)

        except ConnectionClosed:
            logger.info("[UNITY-CTRL] Conexión cerrada con %s", remoto)
        finally:
            self.clientes_unity.discard(websocket)

    async def procesar_frame_unity(self, payload: dict[str, Any]) -> None:
        """Detecta objetivos en un frame y entrega el resultado al modelo multiagente."""
        if self.servicio_deteccion is None:
            raise RuntimeError("El servicio de detección no está inicializado.")

        resultado = await self.servicio_deteccion.procesar_mensaje(payload)
        if "error" in resultado:
            logger.warning(
                "[DETECCION] Error procesando frame (dron=%s, frame=%s): %s",
                resultado.get("drone_id"),
                resultado.get("frame_id"),
                resultado["error"],
            )
            return

        comandos = self.modelo.procesar_mensaje_deteccion(resultado)
        self.modelo.step()

        if comandos:
            respuesta_unity = {
                "tipo": "ACTUALIZACION_MISION",
                "objetivos_encontrados": [
                    {"x": ox, "z": oz} for ox, oz in self.modelo.objetivos_encontrados
                ],
                "comandos": comandos,
            }
            await self.enviar_a_unity(respuesta_unity)

    async def iniciar(self) -> None:
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                pass

        logger.info(
            "Iniciando Orquestador AgentPy | Unity en ws://%s:%d | Detección en memoria",
            self.host_unity,
            self.puerto_unity,
        )

        async with ServicioDeteccion() as servicio:
            self.servicio_deteccion = servicio
            try:
                async with serve(
                    self.manejar_cliente_unity,
                    self.host_unity,
                    self.puerto_unity,
                    max_size=16 * 1024 * 1024,
                ):
                    await stop_event.wait()
            finally:
                self.servicio_deteccion = None
        logger.info("Orquestador detenido limpiamente.")


if __name__ == "__main__":
    orquestador = OrquestadorSwarm()
    try:
        asyncio.run(orquestador.iniciar())
    except KeyboardInterrupt:
        pass


"""
Orquestador WebSocket para AgentPy (Swarm):
1. Recibe frames y telemetría de Unity en ws://0.0.0.0:8766.
2. Procesa cada frame con el servicio de detección en memoria.
3. Envía rutas y actualizaciones de misión a Unity por la misma conexión.
"""

from __future__ import annotations

import asyncio
import base64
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

    def construir_mensajes_rutas_iniciales(self) -> list[dict[str, Any]]:
        """Genera un comando set_route compatible con Unity para cada dron."""
        mensajes = []
        for drone_id, agente in self.modelo.drones.items():
            mensajes.append(
                {
                    "type": "set_route",
                    "drone": self._nombre_unity(drone_id),
                    "altitude": self.modelo.altura,
                    "waypoints": [{"x": wp[0], "z": wp[1]} for wp in agente.waypoints],
                }
            )
        return mensajes

    @staticmethod
    def _normalizar_id_dron(drone_id: Any) -> str:
        return str(drone_id).strip().lower()

    @staticmethod
    def _nombre_unity(drone_id: str) -> str:
        return drone_id.replace("dron_", "Dron_", 1)

    @staticmethod
    def _vector3_unity(value: Any) -> list[float]:
        if isinstance(value, dict):
            return [float(value[axis]) for axis in ("x", "y", "z")]
        if isinstance(value, (list, tuple)) and len(value) == 3:
            return [float(component) for component in value]
        raise ValueError("La posición del dron debe ser un Vector3 de Unity.")

    def construir_payload_deteccion(self, captura: dict[str, Any], imagen: bytes) -> dict[str, Any]:
        """Adapta los metadatos de captura y el JPG binario al contrato de ServicioDeteccion."""
        return {
            "frame_id": captura.get("seq"),
            "drone_id": self._normalizar_id_dron(captura.get("drone")),
            "pos": self._vector3_unity(captura.get("pos")),
            "yaw": captura.get("yaw"),
            "image": base64.b64encode(imagen).decode("ascii"),
        }

    async def enviar_comandos_iniciales(self, websocket: ServerConnection) -> None:
        mensajes = self.construir_mensajes_rutas_iniciales()
        for mensaje in mensajes:
            await websocket.send(json.dumps(mensaje))
        logger.info("Rutas iniciales enviadas (%d drones).", len(mensajes))

    async def enviar_a_unity(self, payload: dict[str, Any]) -> None:
        """Envía un comando JSON a todas las instancias de Unity conectadas."""
        if not self.clientes_unity:
            logger.warning(
                "Comando listo (%s), pero Unity aún no está conectado al puerto %d.",
                payload.get("type"),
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
        captura_pendiente: dict[str, Any] | None = None

        try:
            # Unity envía hello primero; cada capture JSON va seguido de su JPG binario.
            async for mensaje_raw in websocket:
                if isinstance(mensaje_raw, bytes):
                    if captura_pendiente is None:
                        logger.warning("[UNITY-CTRL] Se recibió un JPG sin metadatos capture.")
                        continue
                    try:
                        payload_deteccion = self.construir_payload_deteccion(
                            captura_pendiente,
                            mensaje_raw,
                        )
                    except (KeyError, TypeError, ValueError) as exc:
                        logger.warning("[UNITY-CTRL] Metadatos de captura inválidos: %s", exc)
                    else:
                        await self.procesar_frame_unity(payload_deteccion)
                    captura_pendiente = None
                    continue

                try:
                    payload = json.loads(mensaje_raw)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    logger.warning("[UNITY-CTRL] Mensaje JSON inválido desde %s: %s", remoto, exc)
                    continue

                if not isinstance(payload, dict):
                    logger.warning("[UNITY-CTRL] Se esperaba un objeto JSON desde %s.", remoto)
                    continue

                tipo = payload.get("type")
                if captura_pendiente is not None:
                    logger.warning("[UNITY-CTRL] Llegó otro JSON antes del JPG de la captura pendiente.")
                    captura_pendiente = None
                if tipo == "hello":
                    await self.enviar_comandos_iniciales(websocket)
                elif tipo == "telemetry":
                    drone_id = self._normalizar_id_dron(payload.get("drone"))
                    agente = self.modelo.drones.get(drone_id)
                    if agente is not None:
                        try:
                            agente.actualizar_telemetria(
                                self._vector3_unity(payload.get("pos")),
                                float(payload["yaw"]),
                            )
                        except (KeyError, TypeError, ValueError) as exc:
                            logger.warning("[UNITY-CTRL] Telemetría inválida de %s: %s", drone_id, exc)
                elif tipo == "capture":
                    captura_pendiente = payload
                elif tipo not in {
                    "inspect_started",
                    "inspect_done",
                    "inspect_rejected",
                    "route_done",
                }:
                    logger.debug("[UNITY-CTRL] Mensaje Unity ignorado: %s", tipo)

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
            for comando in comandos:
                target = comando["target"]
                await self.enviar_a_unity(
                    {
                        "type": "inspect",
                        "drone": self._nombre_unity(comando["drone_id"]),
                        "id": f'{comando["drone_id"]}_{resultado["frame_id"]}',
                        "mode": "bajar",
                        "x": target["x"],
                        "z": target["z"],
                    }
                )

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

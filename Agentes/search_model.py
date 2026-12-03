import agentpy as ap
import math
import numpy as np
from .drone_agent import DroneAgent

def calcular_espaciado_lawnmower(altura: float = 40.0, fov_deg: float = 30.0, traslape: float = 0.25) -> float:
    ancho_huella = 2.0 * altura * math.tan(math.radians(fov_deg) / 2.0)
    return ancho_huella * (1.0 - traslape)  # ~16.07m con los valores de config.py

def generar_lawnmower(x_min: float, x_max: float, z_min: float, z_max: float, spacing: float):
    waypoints = []
    xs = np.arange(x_min + spacing / 2.0, x_max, spacing)
    for i, x in enumerate(xs):
        if i % 2 == 0:
            waypoints.extend([(round(float(x), 2), z_min), (round(float(x), 2), z_max)])
        else:
            waypoints.extend([(round(float(x), 2), z_max), (round(float(x), 2), z_min)])
    return waypoints

class SearchModel(ap.Model):
    def setup(self):
        self.ancho_mapa = self.p.get("ancho_mapa", 150.0)
        self.largo_mapa = self.p.get("largo_mapa", 150.0)
        self.x_min = self.p.get("x_min", 0.0)
        self.x_max = self.p.get("x_max", self.x_min + self.ancho_mapa)
        self.z_min = self.p.get("z_min", 0.0)
        self.z_max = self.p.get("z_max", self.z_min + self.largo_mapa)
        self.ancho_mapa = self.x_max - self.x_min
        self.largo_mapa = self.z_max - self.z_min
        self.altura = self.p.get("altura", 40.0)
        self.fov = self.p.get("fov", 30.0)
        
        spacing = calcular_espaciado_lawnmower(self.altura, self.fov, traslape=0.25)
        self.distancia_captura = round(spacing * 0.7, 2)  # Para que Unity sepa cada cuánto tomar foto
        
        n_drones = 3
        franja = self.ancho_mapa / n_drones
        self.drones = {}

        for i in range(n_drones):
            d_id = f"dron_{i+1}"
            wps = generar_lawnmower(
                self.x_min + i * franja,
                self.x_min + (i + 1) * franja,
                self.z_min,
                self.z_max,
                spacing,
            )
            agente = DroneAgent(self, drone_id=d_id, waypoints=wps)
            self.drones[d_id] = agente

        self.objetivos_encontrados = []

    def procesar_mensaje_deteccion(self, msg: dict) -> list[dict]:
        """Procesa el resultado del servicio de detección y devuelve comandos si hay cambios."""
        d_id = msg.get("drone_id")
        if d_id not in self.drones:
            return []

        agente = self.drones[d_id]
        agente.actualizar_telemetria(msg["pos"], msg["yaw"])

        comandos = []
        detecciones = msg.get("detections", [])
        
        # Filtrar detecciones con confianza alta (ej. > 0.55)
        validas = [d for d in detecciones if d["conf"] >= 0.55]

        if validas and agente.estado == "PATRULLANDO":
            mejor = max(validas, key=lambda d: d["conf"])
            wx, wz = mejor["world_pos"]
            
            # Evitar reportar a la misma persona dos veces (radio de 5m)
            ya_registrado = any(math.hypot(wx - ox, wz - oz) < 5.0 for ox, oz in self.objetivos_encontrados)
            
            if not ya_registrado:
                self.objetivos_encontrados.append((wx, wz))
                agente.estado = "HOVER_OBJETIVO"
                agente.objetivo_asignado = [wx, wz]
                
                comandos.append({
                    "drone_id": d_id,
                    "accion": "HOVER_OBJETIVO",
                    "target": {"x": wx, "y": self.altura, "z": wz}
                })
        return comandos
import agentpy as ap
import math

class DroneAgent(ap.Agent):
    def setup(self, drone_id: str, waypoints: list[tuple[float, float]]):
        self.drone_id = drone_id
        self.waypoints = waypoints
        self.idx_wp = 0
        self.pos = [0.0, 40.0, 0.0]  # [x, y, z]
        self.yaw = 0.0
        self.estado = "PATRULLANDO"  # PATRULLANDO | HOVER_OBJETIVO | REPLANIFICANDO
        self.objetivo_asignado = None

    def actualizar_telemetria(self, pos: list[float], yaw: float):
        self.pos = pos
        self.yaw = yaw
        # Verificar si ya llegó al waypoint actual (tolerancia de 1.5m)
        if self.estado == "PATRULLANDO" and self.idx_wp < len(self.waypoints):
            tx, tz = self.waypoints[self.idx_wp]
            dist = math.hypot(self.pos[0] - tx, self.pos[2] - tz)
            if dist < 1.5:
                self.idx_wp += 1
"""
Proyección geométrica de bounding boxes 2D (cámara nadir) a coordenadas 3D del mundo (plano X, Z de Unity).
"""

from __future__ import annotations

import math
from typing import Sequence

try:
    from .config import ConvencionEjes
except ImportError:
    from config import ConvencionEjes


def calcular_huella_suelo(
    altura_m: float,
    fov_horizontal_deg: float = 30.0,
    aspect_ratio: float = 1.0,
) -> tuple[float, float]:
    """
    Calcula las dimensiones (ancho, alto) en metros de la huella proyectada por la cámara en el suelo.

    Args:
        altura_m: Altura del dron sobre el suelo en metros (pos[1] en Unity).

        fov_horizontal_deg: Campo de visión horizontal de la cámara en grados.

        aspect_ratio: Relación de aspecto de la imagen (ancho_img / alto_img).

    Returns:
        Tupla (ancho_huella_m, alto_huella_m).
    """
    if altura_m <= 0:
        raise ValueError(f"La altura del dron debe ser mayor a 0 metros (recibido: {altura_m}).")
    if not (0.0 < fov_horizontal_deg < 180.0):
        raise ValueError(f"El FOV horizontal debe estar entre 0 y 180 grados (recibido: {fov_horizontal_deg}).")
    if aspect_ratio <= 0:
        raise ValueError(f"El aspect_ratio debe ser mayor a 0 (recibido: {aspect_ratio}).")

    fov_rad = math.radians(fov_horizontal_deg)
    ancho_huella_m = 2.0 * altura_m * math.tan(fov_rad / 2.0)
    alto_huella_m = ancho_huella_m / aspect_ratio
    return ancho_huella_m, alto_huella_m


def bbox_a_mundo(
    bbox_norm: Sequence[float],
    pos_dron: Sequence[float],
    yaw_deg: float,
    fov_horizontal_deg: float = 30.0,
    aspect_ratio: float = 1.0,
    convencion: ConvencionEjes | None = None,
) -> tuple[float, float]:
    """
    Convierte una bounding box normalizada [x1, y1, x2, y2] a coordenadas del mundo (wx, wz) en Unity.

    Supuesto geométrico:
    - Cámara en nadir (apuntando verticalmente hacia -Y) centrada debajo del dron.
    - Plano del suelo en Unity: (X, Z), con altura Y = pos_dron[1].
    - A yaw = 0°, el frente del dron apunta hacia +Z y su derecha hacia +X.
    - El yaw gira en sentido horario visto desde arriba.

    Args:
        bbox_norm: Bounding box normalizada [x1, y1, x2, y2] en el rango [0, 1].

        pos_dron: Posición del dron [x, y, z] en metros (donde y es la altura sobre el suelo).

        yaw_deg: Orientación (yaw) del dron en grados.

        fov_horizontal_deg: FOV horizontal de la cámara en grados (default 30°).

        aspect_ratio: Relación ancho_img / alto_img (default 1.0 para imágenes cuadradas).

        convencion: Parámetros opcionales de convención de ejes.

    Returns:
        Tupla (wx, wz) con la posición estimada de la persona en el plano del suelo (en metros).
    """
    if len(bbox_norm) != 4:
        raise ValueError(f"bbox_norm debe tener 4 elementos [x1, y1, x2, y2], recibido: {bbox_norm}")
    if len(pos_dron) != 3:
        raise ValueError(f"pos_dron debe tener 3 elementos [x, y, z], recibido: {pos_dron}")

    conv = convencion or ConvencionEjes()

    x_dron, altura_m, z_dron = float(pos_dron[0]), float(pos_dron[1]), float(pos_dron[2])
    x1, y1, x2, y2 = float(bbox_norm[0]), float(bbox_norm[1]), float(bbox_norm[2]), float(bbox_norm[3])

    # Centro de la bounding box en coordenadas normalizadas (origen arriba-izquierda: X derecha, Y abajo)
    cx = (x1 + x2) * 0.5
    cy = (y1 + y2) * 0.5

    if conv.invertir_eje_x_imagen:
        cx = 1.0 - cx
    if conv.invertir_eje_y_imagen:
        cy = 1.0 - cy

    # Dimensiones de la huella en el suelo según la altura real del mensaje
    ancho_huella_m, alto_huella_m = calcular_huella_suelo(
        altura_m=altura_m,
        fov_horizontal_deg=fov_horizontal_deg,
        aspect_ratio=aspect_ratio,
    )

    # Desplazamientos locales respecto al dron (en metros)
    offset_derecha = (cx - 0.5) * ancho_huella_m
    offset_adelante = (0.5 - cy) * alto_huella_m

    # Ángulo yaw ajustado según la convención configurada
    yaw_efectivo_deg = yaw_deg + conv.yaw_offset_deg
    if not conv.sentido_yaw_horario:
        yaw_efectivo_deg = -yaw_efectivo_deg

    yaw_rad = math.radians(yaw_efectivo_deg)
    sin_yaw = math.sin(yaw_rad)
    cos_yaw = math.cos(yaw_rad)

    # Rotación al marco global de Unity:
    # vector_adelante = (sin(yaw), cos(yaw)), vector_derecha = (cos(yaw), -sin(yaw))
    wx = x_dron + offset_derecha * cos_yaw + offset_adelante * sin_yaw
    wz = z_dron - offset_derecha * sin_yaw + offset_adelante * cos_yaw

    return wx, wz


def ejecutar_pruebas_proyeccion() -> None:
    """
    Ejecuta las pruebas obligatorias de proyección bbox -> mundo y verifica la consistencia con Unity.
    """
    print("=== Ejecutando pruebas unitarias de bbox_a_mundo() ===")
    pos = [0.0, 40.0, 0.0]
    fov = 30.0
    ancho_huella, alto_huella = calcular_huella_suelo(altura_m=40.0, fov_horizontal_deg=fov, aspect_ratio=1.0)
    mitad_huella = ancho_huella / 2.0  # ~10.7179677 m
    print(f"Huella a 40m con FOV 30°: {ancho_huella:.4f}m x {alto_huella:.4f}m (mitad = {mitad_huella:.4f}m)")

    # 1. Prueba obligatoria 1: Dron en (0, 40, 0), yaw 0, bbox en el centro -> world_pos = (0, 0)
    wx1, wz1 = bbox_a_mundo([0.4, 0.4, 0.6, 0.6], pos_dron=pos, yaw_deg=0.0, fov_horizontal_deg=fov)
    assert math.isclose(wx1, 0.0, abs_tol=1e-6) and math.isclose(wz1, 0.0, abs_tol=1e-6), (
        f"Fallo Prueba 1: esperado (0, 0), obtenido ({wx1}, {wz1})"
    )
    print(f"[OK] Prueba 1 (Centro, yaw=0°): world_pos = ({wx1:.4f}, {wz1:.4f})")

    # 2. Prueba obligatoria 2: Mismo dron, bbox en el borde derecho (cx=1.0, cy=0.5) -> world_pos ≈ (10.7, 0)
    wx2, wz2 = bbox_a_mundo([1.0, 0.4, 1.0, 0.6], pos_dron=pos, yaw_deg=0.0, fov_horizontal_deg=fov)
    assert math.isclose(wx2, mitad_huella, rel_tol=1e-5) and math.isclose(wz2, 0.0, abs_tol=1e-6), (
        f"Fallo Prueba 2: esperado ({mitad_huella:.4f}, 0), obtenido ({wx2:.4f}, {wz2:.4f})"
    )
    assert math.isclose(round(wx2, 1), 10.7, abs_tol=1e-6)
    print(f"[OK] Prueba 2 (Borde derecho cx=1.0, cy=0.5, yaw=0°): world_pos = ({wx2:.4f}, {wz2:.4f}) ≈ (10.7, 0.0)")

    # 3. Prueba obligatoria 3: Mismo caso (borde derecho cx=1.0, cy=0.5) con yaw=90°
    # En Unity: si el dron mira al Este (+X, yaw=90°), su ala derecha apunta al Sur (-Z).
    # Por tanto, un objeto en el borde derecho de la imagen debe proyectarse a (0.0, -10.718).
    wx3, wz3 = bbox_a_mundo([1.0, 0.4, 1.0, 0.6], pos_dron=pos, yaw_deg=90.0, fov_horizontal_deg=fov)
    assert math.isclose(wx3, 0.0, abs_tol=1e-6) and math.isclose(wz3, -mitad_huella, rel_tol=1e-5), (
        f"Fallo Prueba 3: esperado (0, {-mitad_huella:.4f}), obtenido ({wx3:.4f}, {wz3:.4f})"
    )
    print(
        f"[OK] Prueba 3 (Borde derecho cx=1.0, cy=0.5, yaw=90°): world_pos = ({wx3:.4f}, {wz3:.4f}) "
        "-> Rotación horaria consistente con Unity (derecha del dron apunta a -Z)."
    )

    # 4. Prueba adicional: Borde superior/adelante (cx=0.5, cy=0.0) con yaw=90° -> apunta hacia +X (10.718, 0)
    wx4, wz4 = bbox_a_mundo([0.4, 0.0, 0.6, 0.0], pos_dron=pos, yaw_deg=90.0, fov_horizontal_deg=fov)
    assert math.isclose(wx4, mitad_huella, rel_tol=1e-5) and math.isclose(wz4, 0.0, abs_tol=1e-6)
    print(f"[OK] Prueba 4 (Borde superior cx=0.5, cy=0.0, yaw=90°): world_pos = ({wx4:.4f}, {wz4:.4f})")

    print("=== Todas las pruebas geométricas pasaron exitosamente ===\n")


if __name__ == "__main__":
    ejecutar_pruebas_proyeccion()

from pathlib import Path
import shutil, os

src = Path("/home/mflores/Escuela/Quinto Semestre/Agentes/Codigo/InterseccionYOLO/datasets/VisDrone")
dst = Path("/home/mflores/Escuela/Quinto Semestre/Agentes/Codigo/Control-Central/Deteccion/Entrenamiento/VisDrone_1Clase")

img_src = src / "images" / "test"
lbl_src = src / "labels" / "test"
img_dst = dst / "images" / "test"
lbl_dst = dst / "labels" / "test"

img_dst.parent.mkdir(parents=True, exist_ok=True)
lbl_dst.mkdir(parents=True, exist_ok=True)

# Imágenes: hardlinks (sin espacio extra si es el mismo disco)
if not img_dst.exists():
    try:
        shutil.copytree(img_src, img_dst, copy_function=os.link)
    except OSError:
        shutil.copytree(img_src, img_dst)

# Etiquetas: solo clases 0 y 1, todas pasan a clase 0
n = 0
for f in lbl_src.glob("*.txt"):
    out = []
    for line in f.read_text().splitlines():
        parts = line.split()
        if parts and parts[0] in ("0", "1"):
            out.append("0 " + " ".join(parts[1:]))
    (lbl_dst / f.name).write_text("\n".join(out) + ("\n" if out else ""))
    n += 1
print(f"test: {n} archivos")
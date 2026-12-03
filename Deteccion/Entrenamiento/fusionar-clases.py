from pathlib import Path
import shutil, os

base = Path("/home/mflores/Escuela/Quinto Semestre/Agentes/Codigo/Control-Central/Deteccion/Entrenamiento")
src = base / "VisDrone_2Clases"
dst = base / "VisDrone_1Clase"

for split in ["train", "val"]:
    img_src = src / "images" / split
    lbl_src = src / "labels" / split
    img_dst = dst / "images" / split
    lbl_dst = dst / "labels" / split

    img_dst.parent.mkdir(parents=True, exist_ok=True)
    lbl_dst.mkdir(parents=True, exist_ok=True)

    # Imágenes: hardlinks (archivos reales sin ocupar espacio extra)
    if not img_dst.exists():
        try:
            shutil.copytree(img_src, img_dst, copy_function=os.link)
        except OSError:
            shutil.copytree(img_src, img_dst)

    # Etiquetas: todas pasan a clase 0
    n = 0
    for f in lbl_src.glob("*.txt"):
        out = []
        for line in f.read_text().splitlines():
            parts = line.split()
            if parts:
                out.append("0 " + " ".join(parts[1:]))
        (lbl_dst / f.name).write_text("\n".join(out) + ("\n" if out else ""))
        n += 1
    print(f"{split}: {n} archivos")
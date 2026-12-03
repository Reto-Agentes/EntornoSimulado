from pathlib import Path
import shutil, os

src = Path("/home/mflores/Escuela/Quinto Semestre/Agentes/Codigo/InterseccionYOLO/datasets/VisDrone")
dst = Path("/home/mflores/Escuela/Quinto Semestre/Agentes/Codigo/Control-Central/Deteccion/Entrenamiento/VisDrone_2Clases")

KEEP = {"0", "1"}  # 0 = pedestrian, 1 = people

for split in ["train", "val"]:
    img_src = src / "images" / split
    lbl_src = src / "labels" / split
    img_dst = dst / "images" / split
    lbl_dst = dst / "labels" / split

    # Quitar el enlace simbólico anterior si existe
    if img_dst.is_symlink():
        img_dst.unlink()

    img_dst.parent.mkdir(parents=True, exist_ok=True)
    lbl_dst.mkdir(parents=True, exist_ok=True)

    if not img_dst.exists():
        try:
            # Hardlinks: son archivos reales, no ocupan espacio extra (mismo disco)
            shutil.copytree(img_src, img_dst, copy_function=os.link)
        except OSError:
            # Si están en discos distintos, copia normal
            shutil.copytree(img_src, img_dst)

    total_in, total_out = 0, 0
    for f in lbl_src.glob("*.txt"):
        lines = [l for l in f.read_text().splitlines() if l.strip()]
        kept = [l for l in lines if l.split()[0] in KEEP]
        total_in += len(lines)
        total_out += len(kept)
        (lbl_dst / f.name).write_text("\n".join(kept) + ("\n" if kept else ""))

    print(f"{split}: {len(list(lbl_dst.glob('*.txt')))} archivos, {total_in} -> {total_out} etiquetas")
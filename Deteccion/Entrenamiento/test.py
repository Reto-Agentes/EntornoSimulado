from ultralytics import YOLO

BASE = "/home/mflores/Escuela/Quinto Semestre/Agentes/Codigo/Control-Central/Deteccion/Entrenamiento"
DATA = "visdrone_1cls.yaml"

def evaluar(pesos, nombre):
    model = YOLO(pesos)
    m = model.val(data=DATA, split="test", imgsz=960, max_det=1000, name=nombre)
    print(nombre, "mAP50:", m.box.map50, "mAP50-95:", m.box.map,
          "P:", m.box.mp, "R:", m.box.mr)

def main():
    evaluar("VisDrone-n.pt", "test-n")
    evaluar("VisDrone-s.pt", "test-s")

if __name__ == '__main__':
    main()
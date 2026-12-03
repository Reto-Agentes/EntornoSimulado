from ultralytics import YOLO

DATA = "/home/mflores/Escuela/Quinto Semestre/Agentes/Codigo/Control-Central/Deteccion/Entrenamiento/visdrone_1cls.yaml"

def entrenar(pesos, nombre):
    model = YOLO(pesos)
    model.train(
        data=DATA,
        epochs=100,
        imgsz=960,
        batch=8,
        name=nombre,
        seed=0,
    )

def main():
    entrenar("yolo26n.pt", "VisDrone-n")
    entrenar("yolo26s.pt", "VisDrone-s")

if __name__ == '__main__':
    main()
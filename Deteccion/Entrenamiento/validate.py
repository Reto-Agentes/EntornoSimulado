from ultralytics import YOLO

def main():
    #model = YOLO("VisDrone-n.pt")
    model = YOLO("Modelos/VisDrone-s.pt")

    metrics = model.val(
        data="/home/mflores/Escuela/Quinto Semestre/Agentes/Codigo/Control-Central/Deteccion/Entrenamiento/visdrone_1cls.yaml",
        imgsz=640,
        max_det=1000,
    )

    print("mAP50:", metrics.box.map50)
    print("mAP50-95:", metrics.box.map)
    print("Por clase (mAP50-95):", metrics.box.maps)

if __name__ == '__main__':
    main()
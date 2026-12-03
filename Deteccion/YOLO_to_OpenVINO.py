# Codigo para saber si hay CPU, GPU o NPU en la maquina

# import openvino as ov
#
# core = ov.Core()
# print(core.available_devices)
# for d in core.available_devices:
#     print(d, "->", core.get_property(d, "FULL_DEVICE_NAME"))

from torch.quantization import quantize
from ultralytics import YOLO

# model = YOLO("Entrenamiento/Modelos/VisDrone-n.pt")
model = YOLO("Entrenamiento/Modelos/VisDrone-s.pt")

# Exportar modelo a openVINO FP16
model.export(format="openvino", quantize=16)

# Prueba rapida del modelo exportado a openvino
detector = YOLO("Entrenamiento/Modelos/VisDrone-s_openvino_model/")
result = detector("test_ov.jpg")[0]

for box in result.boxes:
    print(box.cls, box.conf, box.xyxy)

# Mostrar imagen con bounding boxes
result.show()

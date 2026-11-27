"""
train_raciq.py — latih YOLO26n untuk wajah + rempah Raciq.

  python train_raciq.py                       # pakai GPU kalau ada, kalau tidak CPU
  python train_raciq.py --epochs 150 --batch 32

Di Google Colab (GPU gratis): upload folder dataset/ + raciq_data.yaml, lalu
  !pip install ultralytics
  !python train_raciq.py
Hasil terbaik: runs/detect/raciq/weights/best.pt  -> salin ke laptop.
"""
import argparse

from ultralytics import YOLO

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="raciq_data.yaml")
ap.add_argument("--model", default="yolo26n.pt", help="n = paling ringan, cocok untuk laptop CPU")
ap.add_argument("--epochs", type=int, default=120)
ap.add_argument("--imgsz", type=int, default=320, help="samakan dengan resolusi stream (QVGA = 320)")
ap.add_argument("--batch", type=int, default=16)
ap.add_argument("--export", default="openvino", help="openvino (laptop Intel), onnx, atau none")
args = ap.parse_args()

model = YOLO(args.model)            # mulai dari bobot pretrained COCO (transfer learning)
model.train(
    data=args.data,
    epochs=args.epochs,
    imgsz=args.imgsz,
    batch=args.batch,
    patience=30,                    # berhenti otomatis kalau 30 epoch tidak membaik
    name="raciq",
    exist_ok=True,
    # augmentasi yang masuk akal untuk dapur:
    hsv_h=0.01,                     # warna jangan digeser jauh: kunyit vs jahe dibedakan dari warna!
    hsv_s=0.5, hsv_v=0.4,           # variasi terang-gelap lampu dapur
    degrees=10, fliplr=0.5, mosaic=1.0,
)

metrics = model.val()
print(f"mAP50 = {metrics.box.map50:.3f}   mAP50-95 = {metrics.box.map:.3f}")
print("Target demo: mAP50 >= 0.80. Kurang dari itu -> tambah foto kelas yang paling jelek.")

if args.export != "none":
    path = model.export(format=args.export, imgsz=args.imgsz)
    print(f"Model untuk inferensi cepat: {path}")
    print(f"Jalankan: python raciq_vision.py --model {path}")

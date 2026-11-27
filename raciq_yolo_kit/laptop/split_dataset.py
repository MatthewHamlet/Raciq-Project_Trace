"""
split_dataset.py — bagi hasil labeling (format YOLO) jadi train / val.

Masukan: satu folder berisi gambar .jpg dan file label .txt dengan nama sama
(hasil export Label Studio "YOLO", atau gabungan images/ + labels/).

  python split_dataset.py --src export_labelstudio --dst dataset --val 0.2

Hasil:
  dataset/images/train  dataset/labels/train
  dataset/images/val    dataset/labels/val
Gambar tanpa file label dianggap "background" (tidak ada objek) dan tetap dipakai:
itu membantu YOLO belajar meja kosong bukan rempah.
"""
import argparse
import random
import shutil
from collections import Counter
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--src", required=True)
ap.add_argument("--dst", default="dataset")
ap.add_argument("--val", type=float, default=0.2)
ap.add_argument("--seed", type=int, default=42)
args = ap.parse_args()

src = Path(args.src)
images = sorted(p for p in src.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
if not images:
    raise SystemExit(f"Tidak ada gambar di {src}")

def label_for(img: Path):
    for cand in (img.with_suffix(".txt"),
                 Path(str(img.with_suffix(".txt")).replace("/images/", "/labels/").replace("\\images\\", "\\labels\\"))):
        if cand.exists():
            return cand
    return None

random.Random(args.seed).shuffle(images)
n_val = max(1, int(len(images) * args.val))
counts = Counter()
for i, img in enumerate(images):
    split = "val" if i < n_val else "train"
    di, dl = Path(args.dst, "images", split), Path(args.dst, "labels", split)
    di.mkdir(parents=True, exist_ok=True)
    dl.mkdir(parents=True, exist_ok=True)
    shutil.copy2(img, di / img.name)
    lab = label_for(img)
    if lab:
        shutil.copy2(lab, dl / (img.stem + ".txt"))
        for line in lab.read_text().splitlines():
            if line.strip():
                counts[int(line.split()[0])] += 1

print(f"{len(images) - n_val} train, {n_val} val -> {args.dst}/")
print("Jumlah kotak per kelas (id: jumlah):", dict(sorted(counts.items())))
print("Tips: usahakan tiap kelas >= 150 kotak. Kelas yang sedikit akan sering salah tebak.")

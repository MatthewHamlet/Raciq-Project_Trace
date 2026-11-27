"""
capture_dataset.py — ambil foto dataset LANGSUNG dari kamera Raciq.

Kenapa dari kamera robot, bukan HP? Supaya warna, lensa, resolusi, dan sudut
pandang dataset sama persis dengan yang dilihat robot saat demo.

  python capture_dataset.py --label kunyit
  python capture_dataset.py --label wajah --burst 0.7

Tombol:
  SPASI = simpan 1 foto          b = burst on/off (simpan tiap --burst detik)
  i / j / k / l = gerakkan kepala   c = tengah
  q / Esc = selesai
Foto tersimpan di dataset_raw/<label>/  (label hanya untuk merapikan folder;
kotak/bounding box tetap dibuat di Roboflow / Label Studio).
"""
import argparse
import time
from pathlib import Path

import cv2

from raciq_link import RaciqLink

ap = argparse.ArgumentParser()
ap.add_argument("--label", required=True, help="mis. wajah, kunyit, jahe, campuran")
ap.add_argument("--port", default=None)
ap.add_argument("--out", default="dataset_raw")
ap.add_argument("--burst", type=float, default=0.5, help="jeda burst (detik)")
ap.add_argument("--vga", action="store_true", help="ambil 640x480 (lebih detail, stream lebih lambat)")
args = ap.parse_args()

out = Path(args.out) / args.label
out.mkdir(parents=True, exist_ok=True)
link = RaciqLink(args.port)
if args.vga:
    link.send("SIZE VGA")
pan, tilt = 90.0, 95.0
burst, last_burst, saved = False, 0.0, len(list(out.glob("*.jpg")))
print(f"Simpan ke {out}/ (sudah ada {saved} foto)")

try:
    while True:
        f = link.latest(timeout=2.0)
        if f is None:
            link.send("START")
            continue
        img = f[0]
        now = time.time()
        if burst and now - last_burst >= args.burst:
            cv2.imwrite(str(out / f"{args.label}_{int(now * 1000)}.jpg"), img)
            saved, last_burst = saved + 1, now
        view = img.copy()
        cv2.putText(view, f"{args.label}: {saved} foto {'[BURST]' if burst else ''}", (6, 18),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (29, 107, 242), 1, cv2.LINE_AA)
        cv2.imshow("RACIQ dataset", view)
        k = cv2.waitKey(1) & 0xFF
        if k in (ord("q"), 27):
            break
        if k == ord(" "):
            cv2.imwrite(str(out / f"{args.label}_{int(now * 1000)}.jpg"), img)
            saved += 1
        if k == ord("b"):
            burst = not burst
        moves = {ord("i"): (0, 4), ord("k"): (0, -4), ord("j"): (4, 0), ord("l"): (-4, 0)}
        if k in moves:
            pan = min(160, max(20, pan + moves[k][0]))
            tilt = min(140, max(60, tilt + moves[k][1]))
            link.move(pan, tilt)
        if k == ord("c"):
            pan, tilt = 90.0, 95.0
            link.send("CENTER")
        link.keepalive()
finally:
    if args.vga:
        link.send("SIZE QVGA")
    link.close()
    cv2.destroyAllWindows()
    print(f"Selesai. Total {saved} foto di {out}/")

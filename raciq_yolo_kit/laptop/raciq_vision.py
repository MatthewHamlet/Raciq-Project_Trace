"""
raciq_vision.py — otak penglihatan Raciq (jalan di laptop).

ESP32-S3 kirim gambar -> YOLO deteksi wajah & rempah -> hitung sudut -> servo bergerak.

Contoh:
  # Uji awal TANPA training: pakai YOLO pretrained, kelas "person" dianggap wajah
  python raciq_vision.py --model yolo26n.pt --person-as-face

  # Setelah training model Raciq sendiri
  python raciq_vision.py --model runs/detect/raciq/weights/best.pt

  # Kirim event ke aplikasi resep Raciq lewat UDP
  python raciq_vision.py --model best.pt --udp 127.0.0.1:5055

Tombol di jendela video:
  a = AUTO (wajah dulu, lalu rempah)   f = FACE   s = SPICE   m = MANUAL
  i / j / k / l = kepala atas / kiri / bawah / kanan (mode MANUAL)   c = tengah
  1 / 2 = pergi ke preset, Shift+1 / Shift+2 (! / @) = simpan preset
  q / Esc = keluar
"""
import argparse
import json
import math
import socket
import time

import cv2
from ultralytics import YOLO

from raciq_link import RaciqLink

# ===================== KONFIGURASI (sesuaikan) =====================
FACE_CLASS = "wajah"          # nama kelas wajah di dataset kalian
FOV_H_DEG = 62.0              # sudut pandang horizontal OV2640 (lensa standar)
FOV_V_DEG = 48.0
GAIN = 0.6                    # 0..1: tiap frame tutup 60% error (stabil, tidak osilasi)
DEADBAND_DEG = 2.5            # error lebih kecil dari ini -> anggap sudah di tengah
PAN_DIR = 1                   # robot malah menjauh? ganti jadi -1
TILT_DIR = -1
PAN_MIN, PAN_MAX = 20, 160    # samakan dengan firmware
TILT_MIN, TILT_MAX = 60, 140
PAN_HOME, TILT_HOME = 90, 95
LOST_HOLD_S = 2.5             # objek hilang: tunggu dulu sebelum scan
SCAN_SPEED = 25.0             # derajat/detik saat menoleh mencari
LOCK_RADIUS = 0.25            # tetap kunci target lama kalau masih dalam 25% lebar frame
# ===================================================================


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


class Tracker:
    def __init__(self, link, model, args):
        self.link, self.model, self.args = link, model, args
        self.names = model.names
        self.mode = args.mode
        self.last_seen = 0.0
        self.locked = None            # (kind, cx, cy)
        self.scanning = False
        self.scan_pan, self.scan_dir = PAN_HOME, 1
        self.manual_pan, self.manual_tilt = PAN_HOME, TILT_HOME
        self.last_oled, self.oled_text = 0.0, ""
        self.last_seen_emit = 0.0
        self.udp = None
        if args.udp:
            host, port = args.udp.split(":")
            self.udp = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM), (host, int(port)))

    # ---------- event ke aplikasi Raciq ----------
    def emit(self, evt: dict):
        evt["t"] = round(time.time(), 2)
        line = json.dumps(evt, ensure_ascii=False)
        print(line, flush=True)
        if self.udp:
            self.udp[0].sendto(line.encode(), self.udp[1])

    def oled(self, l1, l2=""):
        text = f"{l1}|{l2}"
        if text != self.oled_text and time.time() - self.last_oled > 0.8:
            self.link.send(f"OLED {text}")
            self.oled_text, self.last_oled = text, time.time()

    # ---------- deteksi ----------
    def detect(self, img):
        r = self.model.predict(img, imgsz=self.args.imgsz, conf=self.args.conf, verbose=False)[0]
        h, w = img.shape[:2]
        dets = []
        for (x1, y1, x2, y2), c, s in zip(r.boxes.xyxy.tolist(), r.boxes.cls.tolist(), r.boxes.conf.tolist()):
            name = self.names[int(c)]
            if name == FACE_CLASS or (self.args.person_as_face and name == "person"):
                kind = "face"
                cy = y1 + (y2 - y1) * (0.15 if name == "person" else 0.45)   # area mata
            elif self.args.person_as_face:
                continue                                                   # model COCO: abaikan selain orang
            else:
                kind = "spice"
                cy = (y1 + y2) / 2
            dets.append(dict(kind=kind, label="wajah" if kind == "face" else name, conf=s,
                             box=(int(x1), int(y1), int(x2), int(y2)), cx=(x1 + x2) / 2, cy=cy,
                             area=(x2 - x1) * (y2 - y1)))
        return dets, w, h

    def choose(self, dets, w):
        allowed = {"auto": ("face", "spice"), "face": ("face",), "spice": ("spice",)}.get(self.mode, ())
        cands = [d for d in dets if d["kind"] in allowed]
        if not cands:
            return None
        # 1) tetap kunci target lama (tidak loncat-loncat antar orang / bahan)
        if self.locked:
            kind, lx, ly = self.locked
            same = [d for d in cands if d["kind"] == kind and math.hypot(d["cx"] - lx, d["cy"] - ly) < LOCK_RADIUS * w]
            if same:
                return min(same, key=lambda d: math.hypot(d["cx"] - lx, d["cy"] - ly))
        # 2) prioritas: wajah (terbesar = terdekat), lalu rempah (paling yakin)
        faces = [d for d in cands if d["kind"] == "face"]
        if faces:
            return max(faces, key=lambda d: d["area"])
        return max(cands, key=lambda d: d["conf"])

    # ---------- kontrol ----------
    def control(self, t, w, h, pan_cap, tilt_cap):
        """Model kamera pinhole: ubah piksel -> sudut, lalu koreksi dari sudut SAAT foto diambil."""
        fx = (w / 2) / math.tan(math.radians(FOV_H_DEG / 2))
        fy = (h / 2) / math.tan(math.radians(FOV_V_DEG / 2))
        err_pan = math.degrees(math.atan((t["cx"] - w / 2) / fx))
        err_tilt = math.degrees(math.atan((t["cy"] - h / 2) / fy))
        pan, tilt = pan_cap, tilt_cap
        if abs(err_pan) > DEADBAND_DEG:
            pan = pan_cap - PAN_DIR * GAIN * err_pan
        if abs(err_tilt) > DEADBAND_DEG:
            tilt = tilt_cap - TILT_DIR * GAIN * err_tilt
        pan, tilt = clamp(pan, PAN_MIN, PAN_MAX), clamp(tilt, TILT_MIN, TILT_MAX)
        self.link.move(pan, tilt)
        return err_pan, err_tilt

    def step(self, frame):
        img, pan_cap, tilt_cap, _ = frame
        dets, w, h = self.detect(img)
        now = time.time()
        target, err = None, (0.0, 0.0)

        if self.mode == "manual":
            self.link.move(self.manual_pan, self.manual_tilt)
        else:
            target = self.choose(dets, w)
            if target:
                if not self.locked or self.locked[0] != target["kind"] or self.scanning:
                    self.emit({"evt": "lock", "kind": target["kind"], "label": target["label"],
                               "conf": round(target["conf"], 2)})
                self.locked = (target["kind"], target["cx"], target["cy"])
                self.scanning = False
                self.last_seen = now
                err = self.control(target, w, h, pan_cap, tilt_cap)
                if target["kind"] == "face":
                    self.oled("Halo! :)", f"wajah {target['conf']:.2f}")
                else:
                    self.oled("Bahan:", target["label"])
            elif now - self.last_seen > LOST_HOLD_S:
                if not self.scanning:
                    self.scanning, self.locked = True, None
                    self.scan_pan = pan_cap
                    self.emit({"evt": "scan"})
                    self.oled("Mencari...")
                dt = 1 / max(self.link.fps, 5)
                self.scan_pan += self.scan_dir * SCAN_SPEED * dt
                if not PAN_MIN <= self.scan_pan <= PAN_MAX:
                    self.scan_dir *= -1
                    self.scan_pan = clamp(self.scan_pan, PAN_MIN, PAN_MAX)
                self.link.move(self.scan_pan, TILT_HOME)

        # daftar bahan yang terlihat (1x per detik) -> untuk saran resep di aplikasi
        if now - self.last_seen_emit > 1.0:
            spices = sorted({d["label"] for d in dets if d["kind"] == "spice"})
            if spices:
                self.emit({"evt": "bahan_terlihat", "labels": spices})
            self.last_seen_emit = now

        self.link.keepalive()
        return img, dets, target, err, pan_cap, tilt_cap

    # ---------- tampilan ----------
    def draw(self, img, dets, target, err, pan, tilt, infer_ms):
        h, w = img.shape[:2]
        for d in dets:
            x1, y1, x2, y2 = d["box"]
            col = (29, 107, 242) if d["kind"] == "face" else (40, 180, 80)     # BGR: oranye / hijau
            thick = 3 if d is target else 1
            cv2.rectangle(img, (x1, y1), (x2, y2), col, thick)
            cv2.putText(img, f"{d['label']} {d['conf']:.2f}", (x1, max(12, y1 - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1, cv2.LINE_AA)
        cv2.drawMarker(img, (w // 2, h // 2), (255, 255, 255), cv2.MARKER_CROSS, 16, 1)
        if target:
            cv2.line(img, (w // 2, h // 2), (int(target["cx"]), int(target["cy"])), (29, 107, 242), 1)
        hud = f"{self.mode.upper()}  pan {pan:.0f}  tilt {tilt:.0f}  err {err[0]:+.1f}/{err[1]:+.1f}  " \
              f"{self.link.fps:.0f}fps  yolo {infer_ms:.0f}ms"
        cv2.rectangle(img, (0, h - 20), (w, h), (21, 21, 21), -1)
        cv2.putText(img, hud, (6, h - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA)
        return img

    def key(self, k):
        modes = {ord("a"): "auto", ord("f"): "face", ord("s"): "spice", ord("m"): "manual"}
        if k in modes:
            self.mode = modes[k]
            self.locked, self.scanning = None, False
            self.emit({"evt": "mode", "mode": self.mode})
        step = 4
        moves = {ord("i"): (0, step), ord("k"): (0, -step), ord("j"): (step, 0), ord("l"): (-step, 0)}
        if k in moves and self.mode == "manual":
            dp, dt = moves[k]
            self.manual_pan = clamp(self.manual_pan + PAN_DIR * dp, PAN_MIN, PAN_MAX)
            self.manual_tilt = clamp(self.manual_tilt - TILT_DIR * dt, TILT_MIN, TILT_MAX)
        if k == ord("c"):
            self.manual_pan, self.manual_tilt = PAN_HOME, TILT_HOME
            self.link.send("CENTER")
        if k in (ord("1"), ord("2")):
            self.mode = "manual"
            self.link.send(f"PRESET {chr(k)}")
        if k in (ord("!"), ord("@")):
            self.link.send(f"SAVE {1 if k == ord('!') else 2}")


def main():
    ap = argparse.ArgumentParser(description="Raciq: YOLO face & spice tracker")
    ap.add_argument("--model", default="best.pt", help="file .pt / folder openvino hasil training")
    ap.add_argument("--port", default=None, help="mis. COM5 atau /dev/ttyACM0 (default: otomatis)")
    ap.add_argument("--mode", default="auto", choices=["auto", "face", "spice", "manual"])
    ap.add_argument("--imgsz", type=int, default=320)
    ap.add_argument("--conf", type=float, default=0.5)
    ap.add_argument("--person-as-face", action="store_true", help="uji pakai model COCO pretrained")
    ap.add_argument("--udp", default=None, help="kirim event JSON ke host:port aplikasi Raciq")
    ap.add_argument("--no-window", action="store_true")
    args = ap.parse_args()

    model = YOLO(args.model)
    link = RaciqLink(args.port, on_json=lambda m: print("ESP32:", m, flush=True))
    print(f"Terhubung ke {link.port}. Model: {args.model}. Kelas: {list(model.names.values())}")
    tracker = Tracker(link, model, args)
    tracker.emit({"evt": "mode", "mode": tracker.mode})

    try:
        while True:
            frame = link.latest(timeout=2.0)
            if frame is None:
                print("Belum ada gambar dari ESP32... (cek kabel / firmware)")
                link.send("START")
                continue
            t0 = time.time()
            img, dets, target, err, pan, tilt = tracker.step(frame)
            infer_ms = (time.time() - t0) * 1000
            if not args.no_window:
                cv2.imshow("RACIQ vision", tracker.draw(img, dets, target, err, pan, tilt, infer_ms))
                k = cv2.waitKey(1) & 0xFF
                if k in (ord("q"), 27):
                    break
                if k != 255:
                    tracker.key(k)
    except KeyboardInterrupt:
        pass
    finally:
        link.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

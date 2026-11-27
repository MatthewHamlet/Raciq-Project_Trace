"""
raciq_link.py — koneksi USB ke ESP32-S3 Raciq (camera bridge).

Dipakai oleh raciq_vision.py dan capture_dataset.py.
Protokol ESP32 -> laptop:
    [0xA5][0x5A][type:1][len:4 LE][payload]
    type 1 = frame: int16 pan*10, int16 tilt*10, lalu JPEG
    type 2 = teks JSON
"""
import json
import struct
import threading
import time

import cv2
import numpy as np
import serial
from serial.tools import list_ports

MAGIC = b"\xA5\x5A"
ESPRESSIF_VID = 0x303A


def find_port():
    """Cari port ESP32-S3 secara otomatis (USB native Espressif)."""
    ports = list(list_ports.comports())
    for p in ports:
        if p.vid == ESPRESSIF_VID:
            return p.device
    names = ", ".join(p.device for p in ports) or "(tidak ada)"
    raise RuntimeError(f"ESP32-S3 tidak ditemukan. Port yang ada: {names}. Pakai --port COMx")


class PacketParser:
    """Memecah aliran byte jadi paket. Kalau ada byte rusak, cari MAGIC berikutnya."""

    MAX_LEN = 400_000

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data: bytes):
        self.buf += data
        out = []
        while True:
            i = self.buf.find(MAGIC)
            if i < 0:
                # simpan 1 byte terakhir, siapa tahu awal MAGIC
                del self.buf[:-1]
                break
            if i > 0:
                del self.buf[:i]
            if len(self.buf) < 7:
                break
            ptype = self.buf[2]
            (length,) = struct.unpack_from("<I", self.buf, 3)
            if ptype not in (1, 2) or length > self.MAX_LEN:
                del self.buf[:2]          # header palsu, lanjut cari
                continue
            if len(self.buf) < 7 + length:
                break
            payload = bytes(self.buf[7:7 + length])
            del self.buf[:7 + length]
            out.append((ptype, payload))
        return out


class RaciqLink:
    def __init__(self, port=None, on_json=None):
        self.port = port or find_port()
        self.ser = serial.Serial(self.port, 2_000_000, timeout=0.05)
        self.on_json = on_json or (lambda msg: None)
        self.parser = PacketParser()
        self._lock = threading.Lock()
        self._frame = None            # (image_bgr, pan, tilt, t_received)
        self._new = threading.Event()
        self._running = True
        self.fps = 0.0
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()
        time.sleep(0.3)
        self.send("STOP")
        self.ser.reset_input_buffer()
        self.send("START")
        self._last_send = time.time()

    # ---------- kirim ----------
    def send(self, line: str):
        self.ser.write((line.strip() + "\n").encode())
        self._last_send = time.time()

    def move(self, pan: float, tilt: float):
        self.send(f"PT {pan:.1f} {tilt:.1f}")

    def keepalive(self):
        """Panggil di loop utama. ESP32 berhenti stream kalau 3 detik tanpa perintah."""
        if time.time() - self._last_send > 1.0:
            self.send("PING")

    # ---------- terima ----------
    def _reader(self):
        count, mark = 0, time.time()
        while self._running:
            try:
                data = self.ser.read(self.ser.in_waiting or 1)
            except serial.SerialException:
                break
            if not data:
                continue
            for ptype, payload in self.parser.feed(data):
                if ptype == 1 and len(payload) > 4:
                    pan10, tilt10 = struct.unpack_from("<hh", payload, 0)
                    img = cv2.imdecode(np.frombuffer(payload, np.uint8, offset=4), cv2.IMREAD_COLOR)
                    if img is None:
                        continue
                    with self._lock:
                        self._frame = (img, pan10 / 10.0, tilt10 / 10.0, time.time())
                    self._new.set()
                    count += 1
                elif ptype == 2:
                    try:
                        self.on_json(json.loads(payload.decode(errors="ignore")))
                    except json.JSONDecodeError:
                        pass
            if time.time() - mark >= 1.0:
                self.fps = count / (time.time() - mark)
                count, mark = 0, time.time()

    def latest(self, timeout=1.0):
        """Ambil frame TERBARU (frame lama dibuang supaya tidak ada antrian delay)."""
        if not self._new.wait(timeout):
            return None
        self._new.clear()
        with self._lock:
            return self._frame

    def close(self):
        self._running = False
        try:
            self.send("STOP")
            time.sleep(0.1)
            self.ser.close()
        except Exception:
            pass

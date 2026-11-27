# Log Vibe Coding Raciq

Diperbarui 27 November 2026

## Ringkasan proyek

Dalam 15 sesi prompt (16–17 November 2026), Raciq berubah dari ide menjadi satu paket kode lengkap: firmware ESP32-S3-CAM, 4 sketch kalibrasi, program YOLO di laptop, dan desain robot kardus 3D. Semua kode lolos compile dan alur kamera → YOLO → servo lolos uji dengan ESP32 tiruan, tetapi belum diuji penuh di hardware asli.

Raciq adalah robot asisten dapur berbasis ESP32-S3-CAM: mencari dan menyimpan resep, menyetel timer, memandu langkah memasak, serta memantau suhu, kelembapan, dan gas LPG. Bagian yang dikerjakan bersama AI di log ini adalah **deteksi wajah dan rempah** plus **kepala kamera pan-tilt** yang menoleh ke orang atau bahan yang terdeteksi.

Peran AI: diminta berperan sebagai "robotik master lulusan MIT" yang membimbing tim SMA. Tim memberi arah dan keputusan; AI menulis kode, menguji compile, menjelaskan wiring, dan membantu debug hardware.

**Hasil akhir yang dipakai:**

- Satu board ESP32-S3-CAM N16R8 memegang kamera, 2 servo MG90S, OLED, DHT11, dan MQ-6.
- YOLO26n berjalan di laptop, tersambung ke board lewat 1 kabel USB.
- Servo dan pemanas MQ-6 memakai catu 5 V terpisah (charger HP atau adaptor 2 A), GND disatukan.

```
Laptop (YOLO26n, aplikasi resep)
        │  1 kabel USB: JPEG + sudut servo ⇄ perintah "PT pan tilt"
        ▼
ESP32-S3-CAM N16R8
  ├─ Kamera OV2640
  ├─ Servo PAN (GPIO 47), TILT (GPIO 48)  ← daya 5 V eksternal
  ├─ OLED SSD1306 (SDA 38, SCL 39)        ← 3V3 board
  ├─ DHT11 (GPIO 2)                       ← 3V3 board
  └─ MQ-6 AO (GPIO 1, pembagi 10k/20k)    ← pemanas dari 5 V eksternal
```

## Timeline sesi

Sesi berurutan dari awal; jam dalam WIB. Kolom "Prompt" diringkas dari pesan tim, kolom "Hasil" adalah yang dikirim AI.

| # | Waktu | Prompt tim (ringkas) | Hasil dari AI |
| --- | --- | --- | --- |
| 1 | 16 Nov 20:48 | Pesan pembuka terpotong: "robotik master MIT, project anak SMA..." | AI menanyakan lanjutan pesan |
| 2 | 16 Nov 21:09 | Upload file pin + dokumen FIKSI. Minta face & spice detector, kode Arduino, setup servo pan-tilt, desain kardus 3D 360° oranye-putih | `raciq_tracker.ino` (ESP-DL wajah + Edge Impulse rempah, on-device), halaman 3D Three.js dengan 10 langkah rakit servo, daftar potongan kardus, wiring |
| 3 | 16 Nov 21:24 | Face tracking pakai YOLO, latih bersama rempah, minta step by step setup & integrasi | Arsitektur diubah: ESP32 kirim gambar via USB, YOLO26n di laptop. Firmware `raciq_cam_bridge.ino`, 6 file Python (tracking, ambil dataset, split, training, config), tab "YOLO & integrasi" 11 langkah |
| 4 | 16 Nov 21:51 | Minta kode kalibrasi servo, DHT, MQ, OLED, masing-masing terpisah | 4 sketch kalibrasi; hasil disimpan di memori ESP32 dan dibaca otomatis firmware utama |
| 5 | 16 Nov 23:35 | "Servo di modul ESP kamera kan?" | Konfirmasi: sinyal ke GPIO 47/48 board kamera, daya dari 5 V eksternal; peringatan GPIO 48 bisa dipakai LED RGB |
| 6 | 16 Nov 23:36 | "Di sini D2 ESP kan?" | Penjelasan GPIO 2 untuk DHT, beda label D2 vs GPIO |
| 7 | 16 Nov 23:36 | "Ada 2 ESP kan?" | Cek dokumen FIKSI: hanya 1 board. Peta pin terpakai vs bebas, usulan pin audio I2S |
| 8 | 16 Nov 23:38 | Mau 2 board: servo di board kamera, DHT+MQ+layar di DevKit | Ditanya jenis DevKit (V1 WROOM-32) dan layar (OLED). Mulai ditulis versi 2 board via UART |
| 9 | 16 Nov 23:42 | Dibatalkan: "pakai modul kamera aja" | Firmware satu board: kamera, servo, OLED, DHT, MQ-6 dibagi ke 2 core; alarm gas lokal; data sensor dikirim ke laptop |
| 10 | 17 Nov 00:07 | "Kalau DevKit aja tanpa kamera gimana?" | Penjelasan konsekuensi (deteksi hilang), 3 opsi, rekomendasi tetap ESP32-S3-CAM |
| 11 | 17 Nov 00:09 | Lampu power nyala sebentar lalu mati | Langkah debug: cabut semua, tes board sendiri, pasang modul satu per satu, cek korsleting, power bank auto-off |
| 12 | 17 Nov 00:39 | "How to run kameranya?" | Tes CameraWebServer via WiFi, lalu sistem Raciq via USB; tabel error umum |
| 13 | 17 Nov 06:01 | Modul 5 V tidak nyala, hanya DHT (3V3) yang nyala | Penyebab: pin 5V tidak dialiri saat colok port USB native (pad IN-OUT). Saran: servo & MQ dari 5 V eksternal |
| 14 | 17 Nov 06:03 | "Terus 5 V dari mana?" | Opsi charger HP + kabel/USB breakout, adaptor DC, power bank; tes sementara lewat port COM |
| 15 | 17 Nov 06:03 | "Port COM yang mana?" | Cara bedakan port COM (chip CH343) vs USB native, setting USB CDC On Boot untuk masing-masing |

## Keputusan teknis dan perubahan arah

Arah proyek berubah 4 kali; keputusan yang bertahan adalah satu board ESP32-S3-CAM dengan YOLO26n di laptop.

| Topik | Pilihan awal | Pilihan akhir | Alasan |
| --- | --- | --- | --- |
| Deteksi wajah | ESP-DL di board (bawaan core ESP32 2.0.17) | YOLO26n di laptop | Permintaan tim; wajah dan rempah bisa dilatih dalam satu model; sesuai dokumen FIKSI (AI lokal di laptop via USB) |
| Deteksi rempah | Edge Impulse FOMO di board | Kelas tambahan di model YOLO yang sama | Satu dataset, satu training, akurasi lebih tinggi di laptop |
| Jumlah board | 1 board | 2 board (S3-CAM + DevKit V1) lalu kembali ke 1 board | Tim membatalkan versi 2 board; satu board cukup pin dan tanpa kabel UART lewat leher robot |
| Layar | OLED SSD1306 (file pin) vs TFT GC9A01 (dokumen FIKSI) | OLED SSD1306 I2C | Hanya 2 pin; TFT butuh 5–6 pin sehingga tidak muat bersama audio di satu board |
| Sensor suhu | DHT11 (file pin) vs DHT22 (dokumen) | DHT11, bisa diganti lewat `DHT_TYPE` | Mengikuti file pin |
| Daya servo & MQ-6 | Pin 5V board | Catu 5 V terpisah ≥ 2 A, GND disatukan | Pin 5V lemah atau mati saat colok port USB native; servo menyebabkan board reset |
| Kontrol gerak | Proporsional per piksel | Model kamera pinhole + sudut servo saat foto diambil | Mengoreksi delay USB dan YOLO sehingga kepala tidak overshoot |

Catatan lisensi: Ultralytics YOLO memakai AGPL-3.0. Aman untuk lomba dan kode terbuka; jika Raciq dijual dengan aplikasi tertutup, perlu lisensi Enterprise.

## File dan artefak

Versi terbaru semua kode ada di paket `raciq_1board.zip`. Tidak ada satu pun yang sudah dicoba lengkap di hardware asli.

| File | Jalan di | Fungsi | Status uji |
| --- | --- | --- | --- |
| `raciq_cam_bridge.ino` | ESP32-S3-CAM | Kirim JPEG + sudut servo ke laptop, gerakkan servo, baca DHT & MQ-6, tampilkan OLED, alarm gas lokal | Compile OK (12% flash) |
| `kal_servo.ino` | ESP32-S3-CAM | Cari HOME, MIN, MAX tiap servo; simpan ke memori | Compile OK |
| `kal_dht.ino` | ESP32-S3-CAM | Offset suhu & RH dari alat acuan atau uji garam 75 %RH | Compile OK |
| `kal_mq6.ino` | ESP32-S3-CAM | Pemanasan 3 menit, hitung R0 di udara bersih, perkiraan ppm LPG | Compile OK |
| `kal_oled.ino` | ESP32-S3-CAM | Scan I2C, uji piksel/teks/FPS, simpan alamat, kontras, rotasi | Compile OK (SSD1306 & SH1106) |
| `raciq_vision.py` | Laptop | YOLO26n, pilih & kunci target, hitung sudut, scan, kirim event UDP | Lolos uji end-to-end dengan ESP32 tiruan |
| `raciq_link.py` | Laptop | Protokol paket USB, cari port otomatis | Lolos uji parser (resync byte rusak) |
| `capture_dataset.py` | Laptop | Ambil foto dataset dari kamera robot | Belum diuji |
| `split_dataset.py`, `train_raciq.py`, `raciq_data.yaml` | Laptop / Colab | Bagi train/val, latih YOLO26n 9 kelas, export OpenVINO | Belum diuji (dataset belum ada) |
| `raciq-pinser.txt` | — | Peta pin satu board, pin bebas, catatan daya | — |
| Halaman "Raciq Cardboard Robot" | Browser | Model 3D kardus 360°, langkah rakit servo, wiring, panduan YOLO | Dicek lewat screenshot |
| `raciq_tracker.ino` | — | Versi pertama (ESP-DL on-device) | Tidak dipakai lagi |

## Masalah hardware dan solusinya

Semua masalah hardware sejauh ini berakar di **daya**, bukan di kode.

| Gejala | Penyebab paling mungkin | Solusi | Status |
| --- | --- | --- | --- |
| Lampu power board nyala sebentar lalu mati | Tegangan 3,3 V jatuh: korsleting, servo/MQ-6 menarik arus dari port USB laptop, atau power bank auto-off | Cabut semua modul, tes board sendiri, pasang modul satu per satu, cek 5V-GND dan 3V3-GND dengan multimeter | Belum dikonfirmasi penyebabnya |
| Modul 5 V (servo, MQ-6) tidak nyala, DHT di 3V3 nyala | Pin 5V tidak dialiri saat board dicolok lewat port USB native (pad IN-OUT belum disambung), atau jalur power breadboard terbelah | Servo dan MQ-6 dari catu 5 V terpisah; OLED dan DHT dari 3V3; semua GND disatukan; 5 V adaptor jangan ke pin 5V board | Menunggu catu 5 V |
| Tidak ada sumber 5 V terpisah | — | Charger HP 5 V 2 A + kabel USB dipotong atau modul USB breakout; atau adaptor DC + DC jack | Opsi diberikan |
| Bingung port COM vs USB | Board punya 2 USB-C | COM = ada chip CH343 (tes sensor, pin 5V hidup, USB CDC On Boot: Disabled). USB = langsung ke ESP32 (stream kamera, USB CDC On Boot: Enabled) | Dijelaskan |

Aturan daya yang dipakai di semua kode: **adaptor 5 V ≥ 2 A untuk servo + MQ-6, 3V3 board untuk OLED + DHT, satu GND bersama.**

## Pelajaran dan langkah selanjutnya

Pelajaran terbesar: putuskan arsitektur dan sumber daya di awal, karena 4 perubahan arah menghabiskan sebagian besar waktu sesi.

**Pelajaran vibe coding**

- Kirim konteks lengkap sejak awal (file pin, dokumen rancangan); AI menemukan 3 ketidakcocokan antara keduanya (OLED vs TFT, DHT11 vs DHT22, jumlah board).
- Minta AI menguji kode, bukan hanya menulis: compile dan uji tiruan menangkap 1 error tipe data sebelum sampai ke tim.
- Satu perubahan arah sekaligus; versi 2 board dibatalkan di tengah penulisan kode.
- Masalah hardware dijawab lebih tepat jika disertai foto wiring, nama board, dan sumber daya yang dipakai.

**To-do tim**

- [ ] Siapkan catu 5 V 2 A terpisah (charger HP + USB breakout)
- [ ] Temukan penyebab lampu power mati (tes board tanpa modul)
- [ ] Tes kamera dengan CameraWebServer
- [ ] Jalankan 4 sketch kalibrasi dan `save`
- [ ] Uji tracking dengan `raciq_vision.py --person-as-face`
- [ ] Kumpulkan dataset: wajah 300+, tiap rempah 150–200 foto
- [ ] Label, latih YOLO26n, target mAP50 ≥ 0,80
- [ ] Samakan dokumen FIKSI dengan file pin (OLED, DHT11)

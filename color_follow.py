"""
============================================================
 GREEN CUBE FOLLOWING CAR — Python Server (Kompyuter)
============================================================
 Ishlatish:
   python -m venv venv
   .\\venv\\Scripts\\activate
   pip install -r requirements.txt

 Boshlashdan oldin:
   1. espcam_stream.ino ni ESP32-CAM ga yukla
   2. esp32_motor.ino ni ESP32-S3 ga yukla
   3. Serial monitor orqali ikkisining IP sini ko'r
   4. ESPCAM_IP va ESP32_IP ni quyida yangilash
   5. python color_follow.py
============================================================
"""

import cv2
import numpy as np
import requests
import time
import sys
import threading
from collections import deque

# ──────────────────────────────────────────────────────────
#  IP MANZILLARNI BU YERDA O'ZGARTIRING
# ──────────────────────────────────────────────────────────
ESPCAM_IP  = "192.168.137.203"   # <-- Serial monitor dan ko'ring
ESP32_IP   = "192.168.137.30"   # <-- Serial monitor dan ko'ring
# ──────────────────────────────────────────────────────────

STREAM_URL = f"http://{ESPCAM_IP}:81/stream"
CMD_URL    = f"http://{ESP32_IP}/cmd"

# ── Kamera frame o'lchami ─────────────────────────────────
FRAME_W   = 640
FRAME_H   = 480
CENTER_X  = FRAME_W // 2
CENTER_Y  = FRAME_H // 2

# ── Masofani saqlash: blob maydoni (piksel) ───────────────
# Agar ob'ekt katta ko'rinsa (yaqin) — orqaga
# Agar kichik ko'rinsa (uzoq)      — oldinga
TARGET_AREA    = 18000   # Ideal masofa uchun maydoni
AREA_TOL       = 4000    # Tolerans (+/-)
MIN_AREA       = 800     # Kichikroq blob e'tiborga olinmaydi

# Kub/doira shakl filtri. Rang mos kelsa ham, shakl juda notekis bo'lsa follow qilmaydi.
CUBE_ASPECT_MIN = 0.70   # bounding box eni/bo'yi juda cho'zilib ketmasin
CUBE_ASPECT_MAX = 1.35
CUBE_MIN_EXTENT = 0.45   # kontur bounding boxni yetarlicha to'ldirsin
CUBE_MIN_SOLIDITY = 0.75 # kontur ichida katta teshik/notekislik bo'lmasin

# ── Gorizontal markaz tolerans ────────────────────────────
CENTER_TOL = 55  # piksel

# ── Buyruq yuborish davrligi (soniya) ────────────────────
CMD_INTERVAL = 0.12

# ──────────────────────────────────────────────────────────
#  MJPEG Stream o'quvchi (requests orqali — eng ishonchli)
# ──────────────────────────────────────────────────────────
class MJPEGStream:
    def __init__(self, url):
        self.url   = url
        self.frame = None
        self.running = False
        self._thread = None

    def _read_loop(self):
        while self.running:
            try:
                r = requests.get(self.url, stream=True, timeout=10)
                buf = b""
                for chunk in r.iter_content(chunk_size=4096):
                    if not self.running:
                        break
                    buf += chunk
                    while True:
                        a = buf.find(b'\xff\xd8')
                        b = buf.find(b'\xff\xd9')
                        if a != -1 and b != -1:
                            if b > a:
                                jpg = buf[a:b+2]
                                buf = buf[b+2:]
                                arr   = np.frombuffer(jpg, dtype=np.uint8)
                                frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                                if frame is not None:
                                    self.frame = frame
                            else:
                                # Agar FFD9 (tugash) FFD8 (boshlanish) dan oldin kelsa,
                                # demak stream boshida chala kadr kelgan.
                                # Boshlanishgacha bo'lgan keraksiz baytlarni tashlab yuboramiz.
                                buf = buf[a:]
                        else:
                            break
            except Exception as e:
                if self.running:
                    print(f"[STREAM] Xato: {e} — qayta ulanmoqda...")
                    time.sleep(1)

    def start(self):
        self.running = True
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.running = False

    def read(self):
        return self.frame is not None, self.frame


# ──────────────────────────────────────────────────────────
#  Rang aniqlash
# ──────────────────────────────────────────────────────────
def is_cube_like(contour, area):
    """
    Kontur kubning ko'rinayotgan kvadrat yuzasiga o'xshashligini tekshiradi.
    Bu rang + kvadrat shakl filtri, to'liq object recognition emas.
    """
    x, y, w, h = cv2.boundingRect(contour)
    if w == 0 or h == 0:
        return False

    aspect = w / float(h)
    if aspect < CUBE_ASPECT_MIN or aspect > CUBE_ASPECT_MAX:
        return False

    extent = area / float(w * h)
    if extent < CUBE_MIN_EXTENT:
        return False

    hull = cv2.convexHull(contour)
    hull_area = cv2.contourArea(hull)
    if hull_area <= 0:
        return False

    solidity = area / float(hull_area)
    if solidity < CUBE_MIN_SOLIDITY:
        return False

    perimeter = cv2.arcLength(contour, True)
    approx = cv2.approxPolyDP(contour, 0.04 * perimeter, True)
    if len(approx) < 4 or len(approx) > 12:
        return False

    return True


def detect_color(frame):
    """
    Faqat YASHIL kubikni aniqlaydi.
    Oq, qora, ko'k, qizil va boshqa ranglar e'tiborga olinmaydi.
    Qaytaradi: (rang_nomi, kontur, cx, cy, maydoni, chizish_rangi) yoki None
    """
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)

    # FAQAT YASHIL RANG:
    # H: 38..88  -> yashil diapazon
    # S: 80..255 -> oq/kulrang ranglar tushmasligi uchun saturation baland bo'lishi kerak
    # V: 50..255 -> juda qorong'i/qora joylar tushmasligi uchun brightness past bo'lmasin
    green_mask = cv2.inRange(hsv, np.array([38, 80, 50]), np.array([88, 255, 255]))

    # Shovqinni tozalaymiz
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    green_mask = cv2.morphologyEx(green_mask, cv2.MORPH_OPEN,  kernel, iterations=2)
    green_mask = cv2.morphologyEx(green_mask, cv2.MORPH_CLOSE, kernel, iterations=2)

    cnts, _ = cv2.findContours(green_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None

    best = None
    for c in cnts:
        area = cv2.contourArea(c)
        if area < MIN_AREA:
            continue

        # Rang yashil bo'lsa ham, kubikka o'xshamasa follow qilmaydi
        if not is_cube_like(c, area):
            continue

        M = cv2.moments(c)
        if M["m00"] == 0:
            continue
        cx = int(M["m10"] / M["m00"])
        cy = int(M["m01"] / M["m00"])

        if best is None or area > best[4]:
            best = ("YASHIL", c, cx, cy, area, (0, 220, 0))

    return best


# ──────────────────────────────────────────────────────────
#  Harakat qarorini qabul qilish
# ──────────────────────────────────────────────────────────
def decide_command(cx, area, frame_width):
    """
    Blob o'lchami (masofa) va gorizontal pozitsiya asosida buyruq qaytaradi.
    Avval masofani tartibga solamiz, keyin yo'nalishni.
    """
    # — Masofa nazorati —
    if False and area > TARGET_AREA + AREA_TOL:
        return "ORQAGA"   # Juda yaqin → orqaga
    if False and area < TARGET_AREA - AREA_TOL:
        return "OLDINGA"  # Juda uzoq  → oldinga

    # — Yo'nalish nazorati —
    center_x = frame_width // 2
    if cx < center_x - CENTER_TOL:
        return "CHAP"
    if cx > center_x + CENTER_TOL:
        return "ONG"

    if area > TARGET_AREA + AREA_TOL:
        return "ORQAGA"
    if area < TARGET_AREA - AREA_TOL:
        return "OLDINGA"

    return "STOP"


# ──────────────────────────────────────────────────────────
#  Buyruq yuboruvchi (throttled)
# ──────────────────────────────────────────────────────────
_last_cmd  = ""
_last_time = 0.0
_cmd_map   = {           # ESP32 qabul qiladigan inglizcha nom
    "OLDINGA": "FORWARD",
    "ORQAGA":  "BACKWARD",
    "CHAP":    "RIGHT",
    "ONG":     "LEFT",
    "STOP":    "STOP",
}

def send_command(cmd_uz):
    global _last_cmd, _last_time
    now = time.time()
    if cmd_uz == _last_cmd and now - _last_time < CMD_INTERVAL:
        return
    cmd_en = _cmd_map.get(cmd_uz, "STOP")
    try:
        requests.get(f"{CMD_URL}?cmd={cmd_en}", timeout=0.25)
        _last_cmd  = cmd_uz
        _last_time = now
        print(f"  ► {cmd_uz:8s}  (yashil kubik)")
    except Exception as e:
        print(f"  [XATO] Buyruq yubormadi: {e}")


# ──────────────────────────────────────────────────────────
#  Ekranda chizish
# ──────────────────────────────────────────────────────────
def draw_ui(frame, result, cmd):
    h, w = frame.shape[:2]

    # Markaz chizig'i
    cv2.line(frame, (w//2, 0), (w//2, h), (200, 200, 0), 1)
    cv2.line(frame, (0, h//2), (w, h//2), (200, 200, 0), 1)

    if result:
        name, contour, cx, cy, area, color = result

        # Kontur va markazni chizamiz
        cv2.drawContours(frame, [contour], -1, color, 2)
        cv2.circle(frame, (cx, cy), 10, color, -1)
        cv2.line(frame, (w//2, h//2), (cx, cy), (255, 255, 255), 1)

        # Ma'lumot bloki
        cv2.rectangle(frame, (0, 0), (w, 55), (0, 0, 0), -1)
        cv2.putText(frame, f"Rang: {name}",
                    (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.65, color, 2)
        cv2.putText(frame, f"Maydoni: {int(area):6d} px  |  Buyruq: {cmd}",
                    (8, 46), cv2.FONT_HERSHEY_SIMPLEX, 0.60, (220, 220, 220), 1)

        # Masofa indikatori
        ratio = area / TARGET_AREA
        bar_color = (0, 200, 0) if 0.8 < ratio < 1.2 else (0, 100, 255)
        bar_w = min(int(ratio * 80), 200)
        cv2.rectangle(frame, (w-210, 10), (w-10, 35), (50,50,50), -1)
        cv2.rectangle(frame, (w-210, 10), (w-210+bar_w, 35), bar_color, -1)
        cv2.putText(frame, "Masofa", (w-210, 50),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200,200,200), 1)
    else:
        cv2.rectangle(frame, (0, 0), (w, 40), (0, 0, 0), -1)
        cv2.putText(frame, "Yashil kubik topilmadi — STOP",
                    (8, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (100, 100, 100), 2)

    return frame


# ──────────────────────────────────────────────────────────
#  Asosiy tsikl
# ──────────────────────────────────────────────────────────
def main():
    print("=" * 56)
    print("  GREEN CUBE FOLLOWING CAR — Server")
    print("=" * 56)
    print(f"  ESP32-CAM  : {STREAM_URL}")
    print(f"  ESP32-S3   : {CMD_URL}")
    print("  Q — dasturni to'xtatish")
    print("=" * 56)

    if "x.x" in ESPCAM_IP or "x.x" in ESP32_IP:
        print("\n[DIQQAT] ESPCAM_IP va ESP32_IP ni color_follow.py da yangilang!")
        print("         Serial Monitor dan IP ni ko'ring.")
        sys.exit(1)

    stream = MJPEGStream(STREAM_URL)
    stream.start()
    print("[STREAM] Ulanmoqda...")

    # Birinchi kadrni kutamiz
    timeout = 10
    for _ in range(timeout * 10):
        ok, _ = stream.read()
        if ok:
            break
        time.sleep(0.1)
    else:
        print("[XATO] Stream ochilmadi! ESP32-CAM IP ni tekshiring.")
        stream.stop()
        sys.exit(1)

    print("[STREAM] Ulandi!\n")
    fps_buf = deque(maxlen=20)
    t_prev  = time.time()

    while True:
        ok, frame = stream.read()
        if not ok or frame is None:
            time.sleep(0.03)
            continue

        # FPS hisob
        t_now = time.time()
        fps_buf.append(1.0 / max(t_now - t_prev, 1e-6))
        t_prev = t_now
        fps    = np.mean(fps_buf)

        # Rang aniqlash
        result = detect_color(frame)

        if result:
            _, _, cx, _, area, _ = result
            cmd = decide_command(cx, area, frame.shape[1])
        else:
            cmd = "STOP"

        send_command(cmd)

        # UI
        frame = draw_ui(frame, result, cmd)
        cv2.putText(frame, f"FPS: {fps:.1f}",
                    (FRAME_W-90, FRAME_H-10), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, (160, 160, 160), 1)

        cv2.imshow("Green Cube Following Car", frame)

        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    print("\n[STOP] Dastur to'xtatildi.")
    send_command("STOP")
    stream.stop()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

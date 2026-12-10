"""
Тихий запуск АИС Адаптивного обучения в системном трее Windows (без окон командной строки).
"""

import os
import sys
import socket
import threading
import webbrowser
from http.server import ThreadingHTTPServer

from PIL import Image, ImageDraw
import pystray

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# Перенаправляем stdout/stderr в лог-файл при запуске через pythonw.exe
LOG_PATH = os.path.join(BASE_DIR, 'ais_server.log')
log_file = open(LOG_PATH, 'a', encoding='utf-8', buffering=1)
sys.stdout = log_file
sys.stderr = log_file

from server import AdaptiveAppHandler, ensure_postgres_cluster, stop_postgres_cluster

PORT = int(os.environ.get('PORT', 8000))
URL = f"http://localhost:{PORT}"
_httpd = None


def is_port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(('127.0.0.1', port)) == 0


def create_tray_icon():
    img = Image.new('RGBA', (64, 64), (30, 58, 138, 255))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(37, 99, 235, 255))
    # Буквы АИ / шапочка
    draw.polygon([(32, 14), (54, 26), (32, 38), (10, 26)], fill=(250, 204, 21, 255))
    draw.rectangle([20, 34, 44, 48], fill=(255, 255, 255, 230))
    return img


def start_backend():
    global _httpd
    ensure_postgres_cluster()
    _httpd = ThreadingHTTPServer(('127.0.0.1', PORT), AdaptiveAppHandler)
    _httpd.daemon_threads = True
    _httpd.serve_forever()


def on_open(icon, item):
    webbrowser.open(URL)


def on_exit(icon, item):
    global _httpd
    if _httpd is not None:
        try:
            _httpd.shutdown()
            _httpd.server_close()
        except Exception:
            pass
    stop_postgres_cluster()
    icon.stop()


_INSTANCE_MUTEX = None


def acquire_single_instance():
    """False, если приложение уже запущено (иначе несколько копий стартуют PostgreSQL)."""
    global _INSTANCE_MUTEX
    import ctypes
    _INSTANCE_MUTEX = ctypes.windll.kernel32.CreateMutexW(
        None, False, 'Local\\AIS_AdaptiveLearning_App')
    return ctypes.windll.kernel32.GetLastError() != 183


def main():
    if not acquire_single_instance():
        # Вторая копия не нужна: просто открываем уже работающий сайт.
        webbrowser.open(URL)
        return

    if is_port_in_use(PORT):
        webbrowser.open(URL)
        return

    server_thread = threading.Thread(target=start_backend, daemon=True)
    server_thread.start()

    # Даем серверу секунду на старт и открываем браузер
    threading.Timer(1.5, lambda: webbrowser.open(URL)).start()

    menu = pystray.Menu(
        pystray.MenuItem('Открыть сайт в браузере', on_open, default=True),
        pystray.MenuItem('Остановить сервер и БД', on_exit)
    )
    icon = pystray.Icon('ais_adaptive_learning', create_tray_icon(), 'АИС Адаптивного обучения (localhost:8000)', menu)
    icon.run()


if __name__ == '__main__':
    main()

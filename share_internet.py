"""
Скрипт создания безопасной публичной ссылки в интернет через Localtunnel.
Совместим со всеми версиями Windows и кодировками консоли.
"""

import os
import sys
import time
import urllib.request
import subprocess

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

def get_public_ip():
    try:
        req = urllib.request.Request("https://api.ipify.org", headers={"User-Agent": "curl/7.68.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            return resp.read().decode('utf-8').strip()
    except Exception:
        return "указан на странице перехода"

def copy_to_clipboard(text):
    try:
        cmd = f"echo | set /p={text}| clip"
        subprocess.run(cmd, shell=True)
        return True
    except Exception:
        return False

def main():
    print("=" * 72, flush=True)
    print("   АИС АДАПТИВНОГО ОБУЧЕНИЯ (БГУИР 2026) — ПУБЛИЧНЫЙ ДОСТУП", flush=True)
    print("=" * 72, flush=True)
    print("\n[1/2] Проверка соединения с интернетом и получение внешнего IP...", flush=True)
    ip = get_public_ip()
    
    print("[2/2] Генерация защищенной публичной ссылки через Localtunnel...", flush=True)
    
    try:
        proc = subprocess.Popen(
            ['npx', 'localtunnel', '--port', '8000'],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            shell=True
        )
    except Exception as e:
        print(f"\n[ОШИБКА] Не удалось запустить localtunnel: {e}", flush=True)
        input("\nНажмите Enter для выхода...")
        return

    url = None
    for _ in range(40):
        line = proc.stdout.readline()
        if not line:
            time.sleep(0.5)
            continue
        line_clean = line.strip()
        if 'your url is' in line_clean.lower():
            url = line_clean.split('is:')[-1].strip()
            break
        elif 'error' in line_clean.lower():
            print(f"Сообщение от сервиса: {line_clean}", flush=True)

    if not url:
        print("\n[!] Не удалось получить ссылку автоматически. Проверьте интернет-соединение.", flush=True)
        input("\nНажмите Enter для выхода...")
        return

    copy_to_clipboard(url)
    
    # Записываем в текстовый файл рядом для удобства
    txt_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ВАША_ССЫЛКА_В_ИНТЕРНЕТ.txt')
    try:
        with open(txt_path, 'w', encoding='utf-8') as f:
            f.write(f"ССЫЛКА НА САЙТ:\n{url}\n\nПАРОЛЬ ТУННЕЛЯ (ВНЕШНИЙ IP):\n{ip}\n\nСайт работает, пока открыто черное окно консоли!\n")
    except Exception:
        pass

    print("\n" + "=" * 72, flush=True)
    print("   ГОТОВО! ВАШ САЙТ ТЕПЕРЬ ДОСТУПЕН В ИНТЕРНЕТЕ ИЗ ЛЮБОЙ ТОЧКИ МИРА:", flush=True)
    print("=" * 72, flush=True)
    print(f"\n   -> ССЫЛКА ДЛЯ ДРУЗЕЙ И ПРЕПОДАВАТЕЛЯ:  {url}", flush=True)
    print(f"   -> ПАРОЛЬ ТУННЕЛЯ (Tunnel Password / IP):  {ip}", flush=True)
    print("\n   (Ссылка скопирована в буфер обмена и сохранена в файл ВАША_ССЫЛКА_В_ИНТЕРНЕТ.txt)", flush=True)
    print("=" * 72, flush=True)
    print("\n   КАК ОТКРЫТЬ САЙТ ПО ССЫЛКЕ:", flush=True)
    print("   1. Перейдите по указанной выше ссылке.", flush=True)
    print("   2. При первом входе откроется экран «Friendly Reminder».", flush=True)
    print(f"   3. В поле «Tunnel Password» введите IP: {ip}", flush=True)
    print("   4. Нажмите синюю кнопку «Click to Submit» — и откроется сайт!\n", flush=True)
    print("=" * 72, flush=True)
    print("   ВАЖНО: Не закрывайте это окно консоли,", flush=True)
    print("   пока хотите, чтобы сайт оставался доступным в интернете.", flush=True)
    print("=" * 72, flush=True)

    try:
        proc.wait()
    except KeyboardInterrupt:
        print("\nТуннель остановлен.", flush=True)
        proc.terminate()

if __name__ == '__main__':
    main()

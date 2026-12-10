"""
Сервис почтовых уведомлений АИС Адаптивного обучения.

Реализован на стандартной библиотеке Python (smtplib + email.mime) без внешних
фреймворков. Настройки берутся из переменных окружения:

    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_USE_TLS,
    SMTP_FROM, SMTP_FROM_NAME, APP_URL

Строгий режим: успешная отправка возможна только через реальный SMTP.
Если SMTP не настроен или сервер вернул ошибку — письмо НЕ считается
отправленным: ошибка пишется в email_logs со статусом FAILED и вызывающий
код получает исключение EmailDeliveryError. Никаких заглушек и утечки OTP.
"""

import os
import ssl
import json
import smtplib
import logging
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate, make_msgid

from db.db_manager import execute_query

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_FILE = os.path.join(BASE_DIR, '.env')
LEGACY_ENV_FILE = os.path.join(BASE_DIR, 'smtp.env')

# Переменные, заданные в ОС до старта процесса. Значения, совпадающие с .env,
# считаются загруженными из файла, поэтому остаются перечитываемыми.
_IMPORT_ENV = dict(os.environ)

# Признаки незаполненного шаблона .env.example — такие значения нельзя использовать.
_PLACEHOLDER_MARKERS = (
    'your.email@gmail.com',
    'your-app-password',
    'your-16-char-app-password',
    'change-me',
)

_ENV_FILE_SIGNATURE = None
_FILE_VALUES = {}
ENV_WARNINGS = []

SMTP_HOST = ''
SMTP_PORT = 587
SMTP_USER = ''
SMTP_PASSWORD = ''
SMTP_USE_TLS = True
SMTP_FROM = ''
SMTP_FROM_NAME = 'АИС Адаптивного обучения БГУИР'
SMTP_TIMEOUT = 20
APP_URL = 'http://localhost:8000'


def _strip_inline_comment(value):
    """Убрать хвостовой комментарий вида '587  # STARTTLS' у значения без кавычек."""
    if '#' in value:
        head = value.split('#', 1)[0].rstrip()
        if head:
            return head
    return value


def _parse_env_file(path):
    """Разобрать KEY=VALUE. Возвращает (values, duplicate_keys); побеждает последнее значение."""
    values, seen, duplicates = {}, set(), []
    try:
        with open(path, encoding='utf-8-sig') as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith('#'):
                    continue
                if line.startswith('export '):
                    line = line[7:].lstrip()
                if '=' not in line:
                    continue
                key, value = line.split('=', 1)
                key, value = key.strip(), value.strip()
                if not key:
                    continue
                quoted = len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'")
                if quoted:
                    value = value[1:-1]
                else:
                    value = _strip_inline_comment(value).strip()
                if key in seen:
                    duplicates.append(key)
                seen.add(key)
                values[key] = value
    except OSError as exc:
        logger.warning('Не удалось прочитать %s: %s', path, exc)
    return values, duplicates


def _file_signature():
    """Сигнатура файлов конфигурации для перечитывания .env без перезапуска."""
    parts = []
    for path in (ENV_FILE, LEGACY_ENV_FILE):
        try:
            stat = os.stat(path)
            parts.append((int(stat.st_mtime), stat.st_size))
        except OSError:
            parts.append((0, 0))
    return tuple(parts)


def _collect_file_values():
    values, warnings = {}, []
    # smtp.env устарел и читается первым, затем .env перекрывает его значения.
    for path in (LEGACY_ENV_FILE, ENV_FILE):
        if not os.path.exists(path):
            continue
        file_values, duplicates = _parse_env_file(path)
        values.update(file_values)
        for key in duplicates:
            warnings.append(f'{os.path.basename(path)}: ключ {key} указан несколько раз — '
                            'используется последнее значение.')
    return values, warnings


def _setting(key, default=''):
    """
    Значение настройки. Приоритет: переменная ОС (даже пустая — это явное
    переопределение), затем файл .env. server.py не копирует SMTP_* в
    os.environ, поэтому правки .env применяются без перезапуска.
    """
    if key in _IMPORT_ENV:
        return _IMPORT_ENV[key]
    return _FILE_VALUES.get(key, default)


def _looks_like_placeholder(value):
    text = str(value or '').strip().lower()
    return bool(text) and any(marker in text for marker in _PLACEHOLDER_MARKERS)


def refresh_settings(force=False):
    """
    Перечитать .env, если файл изменился. Вызывается перед каждой отправкой,
    поэтому правка .env применяется без перезапуска приложения.
    """
    global _ENV_FILE_SIGNATURE, _FILE_VALUES, ENV_WARNINGS
    signature = _file_signature()
    if not force and signature == _ENV_FILE_SIGNATURE:
        return False

    _ENV_FILE_SIGNATURE = signature
    _FILE_VALUES, warnings = _collect_file_values()
    ENV_WARNINGS = warnings

    raw_port = str(_setting('SMTP_PORT') or '587').strip()
    try:
        port = int(raw_port)
        if not 0 < port < 65536:
            raise ValueError
    except (TypeError, ValueError):
        port = 587
        ENV_WARNINGS.append(f'SMTP_PORT={raw_port!r} некорректен — используется 587.')

    try:
        timeout = int(_setting('SMTP_TIMEOUT') or 20)
        if timeout <= 0:
            raise ValueError
    except (TypeError, ValueError):
        timeout = 20

    globals().update({
        'SMTP_HOST': str(_setting('SMTP_HOST')).strip(),
        'SMTP_PORT': port,
        'SMTP_USER': str(_setting('SMTP_USER')).strip(),
        'SMTP_PASSWORD': str(_setting('SMTP_PASSWORD')),
        'SMTP_USE_TLS': str(_setting('SMTP_USE_TLS', 'true')).strip().lower()
                        in ('1', 'true', 'yes', 'on'),
        'SMTP_FROM': str(_setting('SMTP_FROM') or _setting('SMTP_USER')
                         or 'noreply@ais-bsuir.local').strip(),
        'SMTP_FROM_NAME': str(_setting('SMTP_FROM_NAME')
                              or 'АИС Адаптивного обучения БГУИР').strip(),
        'SMTP_TIMEOUT': timeout,
        'APP_URL': str(_setting('APP_URL') or 'http://localhost:8000').rstrip('/'),
    })

    for key in ('SMTP_HOST', 'SMTP_USER', 'SMTP_PASSWORD', 'SMTP_FROM'):
        if _looks_like_placeholder(_setting(key)):
            ENV_WARNINGS.append(f'{key} содержит значение-заглушку из .env.example — '
                                'замените его на реальное.')
    return True


refresh_settings(force=True)


def get_env_file():
    """Какой файл конфигурации используется (для отображения в админке)."""
    if os.path.exists(ENV_FILE):
        return ENV_FILE
    if os.path.exists(LEGACY_ENV_FILE):
        return LEGACY_ENV_FILE
    return None


class EmailDeliveryError(Exception):
    """Письмо не отправлено: SMTP не настроен или сервер вернул ошибку."""

    def __init__(self, message, http_status=502, detail=None):
        self.http_status = http_status
        self.detail = detail
        super().__init__(message)


def is_smtp_configured():
    """True, если задан SMTP_HOST — без него отправка невозможна."""
    return bool(SMTP_HOST)


# ==============================================================================
# HTML-ШАБЛОНЫ
# ==============================================================================
def _layout(title, body_html):
    """Единый фирменный HTML-шаблон письма (табличная вёрстка, инлайн-CSS)."""
    year = datetime.now().year
    return f"""<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><title>{title}</title></head>
<body style="margin:0;padding:0;background:#f1f5f9;font-family:Arial,Helvetica,sans-serif;color:#0f172a;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f1f5f9;padding:24px 0;">
    <tr><td align="center">
      <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="background:#ffffff;border-radius:12px;overflow:hidden;box-shadow:0 2px 12px rgba(15,23,42,.08);">
        <tr>
          <td style="background:#1e3a8a;padding:20px 28px;color:#ffffff;">
            <div style="font-size:18px;font-weight:bold;">АИС Адаптивного обучения</div>
            <div style="font-size:12px;opacity:.85;">БГУИР · Кафедра ИТАС</div>
          </td>
        </tr>
        <tr><td style="padding:28px;">
          <h2 style="margin:0 0 16px;font-size:20px;color:#1e3a8a;">{title}</h2>
          {body_html}
        </td></tr>
        <tr>
          <td style="padding:16px 28px;background:#f8fafc;color:#64748b;font-size:12px;">
            Письмо сформировано автоматически АИС Адаптивного обучения БГУИР, {year} г.
            Если вы не запрашивали это действие — просто проигнорируйте письмо.
          </td>
        </tr>
      </table>
    </td></tr>
  </table>
</body></html>"""


def _code_block(code):
    return (
        '<div style="text-align:center;margin:22px 0;">'
        '<span style="display:inline-block;padding:14px 26px;background:#eff6ff;border:1px dashed #2563eb;'
        'border-radius:10px;font-size:32px;letter-spacing:8px;font-weight:bold;color:#1e3a8a;">'
        f'{code}</span></div>'
    )


def _money(value, currency='BYN'):
    try:
        return f"{float(value):.2f} {currency}"
    except (TypeError, ValueError):
        return f"{value} {currency}"


# ==============================================================================
# НИЗКОУРОВНЕВАЯ ОТПРАВКА
# ==============================================================================
def _write_audit(recipient_email, subject, status, error=None):
    """Зафиксировать факт отправки письма в журнале аудита (не ломая бизнес-логику)."""
    details = {
        'subject': subject,
        'to': recipient_email,
        'status': status,
        'smtp': is_smtp_configured(),
        'at': datetime.now().isoformat(timespec='seconds'),
    }
    if error:
        details['error'] = str(error)[:500]
    try:
        execute_query(
            "INSERT INTO audit_logs (user_id, action, details) "
            "VALUES ((SELECT user_id FROM users WHERE email = %s), 'EMAIL_SENT', %s::jsonb);",
            (recipient_email, json.dumps(details, ensure_ascii=False)),
            commit=True
        )
    except Exception as exc:  # аудит не должен ронять отправку
        logger.warning("Не удалось записать аудит письма: %s", exc)


def _log_email(recipient_email, subject, email_type, status, error=None):
    """Записать результат отправки в email_logs для контроля доставки в админке."""
    db_status = 'SENT' if status == 'sent' else 'FAILED'
    error_message = None
    if db_status == 'FAILED':
        error_message = str(error)[:2000] if error else 'Письмо не отправлено'
    try:
        execute_query(
            "INSERT INTO email_logs (recipient, subject, email_type, status, error_message) "
            "VALUES (%s, %s, %s, %s, %s);",
            ((recipient_email or '')[:190], (subject or '')[:255],
             (email_type or 'GENERAL')[:40], db_status, error_message),
            commit=True
        )
    except Exception as exc:
        logger.warning("Не удалось записать email_logs: %s", exc)


def log_delivery_failure(recipient_email, subject, email_type, error):
    """Публично зафиксировать неудачную попытку отправки (без исключения)."""
    _write_audit(recipient_email, subject, 'failed', error)
    _log_email(recipient_email, subject, email_type, 'failed', error)


def get_email_logs(limit=100, status=None):
    """Последние отправки писем с фильтром SENT/FAILED."""
    status = (status or '').strip().upper()
    if status not in ('SENT', 'FAILED'):
        status = None
    if status:
        rows = execute_query(
            "SELECT email_log_id, recipient, subject, email_type, status, error_message, created_at "
            "FROM email_logs WHERE status = %s ORDER BY created_at DESC, email_log_id DESC LIMIT %s;",
            (status, int(limit)), fetch_all=True
        )
    else:
        rows = execute_query(
            "SELECT email_log_id, recipient, subject, email_type, status, error_message, created_at "
            "FROM email_logs ORDER BY created_at DESC, email_log_id DESC LIMIT %s;",
            (int(limit),), fetch_all=True
        )
    for row in rows:
        row['created_at'] = str(row['created_at'])
    return rows


def _tls_mode():
    """Эффективный режим шифрования с учётом порта: 465 = SSL, иначе STARTTLS/plain."""
    if SMTP_PORT == 465:
        return 'ssl'
    return 'starttls' if SMTP_USE_TLS else 'plain'


def _tls_mode_label():
    return {
        'ssl': 'SSL (порт 465)',
        'starttls': 'STARTTLS (порт 587/25)',
        'plain': 'без шифрования',
    }.get(_tls_mode(), 'неизвестно')


def _friendly_smtp_error(exc):
    """Понятное объяснение типовых сбоев SMTP для email_logs и API."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return ('SMTP-сервер отклонил логин или пароль (535). Для Gmail нужен '
                '«пароль приложения», а SMTP_USER должен совпадать с адресом Gmail.')
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return ('SMTP-сервер закрыл соединение. Проверьте порт и режим шифрования: '
                '465 — SSL, 587 — STARTTLS (SMTP_USE_TLS=true).')
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return ('SMTP-сервер не поддерживает требуемый режим шифрования или AUTH. '
                'Проверьте SMTP_PORT и SMTP_USE_TLS.')
    if isinstance(exc, smtplib.SMTPConnectError):
        return 'SMTP-сервер отклонил подключение.'
    if isinstance(exc, socket.gaierror):
        return f'Не удалось разрешить имя SMTP-сервера «{SMTP_HOST}».'
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return 'Таймаут подключения к SMTP-серверу: проверьте сеть или файрвол.'
    if isinstance(exc, ssl.SSLError):
        return 'Ошибка TLS/SSL при подключении к SMTP-серверу.'
    return 'Не удалось отправить письмо через SMTP.'


def get_smtp_settings():
    """Текущая конфигурация SMTP (без пароля) для отображения в админке."""
    refresh_settings()
    return {
        'configured': is_smtp_configured(),
        'host': SMTP_HOST,
        'port': SMTP_PORT,
        'user': SMTP_USER,
        'from': SMTP_FROM,
        'from_name': SMTP_FROM_NAME,
        'use_tls': SMTP_USE_TLS,
        'tls_mode': _tls_mode(),
        'tls_mode_label': _tls_mode_label(),
        'password_set': bool(SMTP_PASSWORD),
        'env_file': get_env_file(),
        'warnings': list(ENV_WARNINGS),
    }


def _deliver(recipient_email, subject, html_body, text_body, email_type):
    """
    Строгая доставка через реальный SMTP.

    Возвращает 'sent' либо поднимает EmailDeliveryError. Любая ошибка
    фиксируется в email_logs (FAILED) с понятным описанием.
    Перед отправкой перечитывает .env, если файл изменился.
    """
    refresh_settings()

    if not recipient_email:
        message = 'Не указан адрес получателя письма.'
        _log_email('', subject, email_type, 'failed', message)
        raise EmailDeliveryError(message, 400)

    placeholder_keys = [key for key in ('SMTP_HOST', 'SMTP_USER', 'SMTP_PASSWORD', 'SMTP_FROM')
                        if _looks_like_placeholder(_setting(key))]
    if placeholder_keys:
        message = ('В .env остались значения-заглушки: ' + ', '.join(placeholder_keys) +
                   '. Замените их на реальные данные почты.')
        _write_audit(recipient_email, subject, 'failed', message)
        _log_email(recipient_email, subject, email_type, 'failed', message)
        raise EmailDeliveryError(message, 503)

    if not is_smtp_configured():
        message = ('Отправка писем не настроена. Заполните SMTP_HOST, SMTP_PORT, '
                   'SMTP_USER, SMTP_PASSWORD и SMTP_FROM в файле .env.')
        _write_audit(recipient_email, subject, 'failed', message)
        _log_email(recipient_email, subject, email_type, 'failed', message)
        raise EmailDeliveryError(message, 503)

    text_body = text_body or _html_to_text(html_body)
    msg = MIMEMultipart('alternative')
    msg['From'] = formataddr((SMTP_FROM_NAME, SMTP_FROM))
    msg['To'] = recipient_email
    msg['Subject'] = subject
    msg['Date'] = formatdate(localtime=True)
    msg['Message-ID'] = make_msgid(domain=SMTP_FROM.split('@')[-1] or 'ais-bsuir.local')
    msg.attach(MIMEText(text_body, 'plain', 'utf-8'))
    msg.attach(MIMEText(html_body, 'html', 'utf-8'))

    server = None
    try:
        context = ssl.create_default_context()

        # Порт 465 — всегда неявный TLS (SSL), флаг SMTP_USE_TLS здесь не нужен.
        if SMTP_PORT == 465:
            server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT,
                                      context=context)
        else:
            server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT)

        server.ehlo()

        if SMTP_PORT != 465:
            if SMTP_USE_TLS:
                server.starttls(context=context)
                server.ehlo()
            elif server.has_extn('starttls'):
                # Не отправляем пароль открытым текстом: повышаем защиту до TLS.
                logger.warning('SMTP_USE_TLS=false, но сервер поддерживает STARTTLS — '
                               'выполняю апгрейд соединения.')
                server.starttls(context=context)
                server.ehlo()
            elif SMTP_USER:
                message = ('SMTP-сервер не поддерживает STARTTLS, а передавать пароль '
                           'открытым текстом небезопасно. Укажите SMTP_PORT=465 '
                           'или SMTP_USE_TLS=true.')
                _write_audit(recipient_email, subject, 'failed', message)
                _log_email(recipient_email, subject, email_type, 'failed', message)
                raise EmailDeliveryError(message, 503)

        if SMTP_USER:
            server.login(SMTP_USER, SMTP_PASSWORD)

        server.send_message(msg)
    except EmailDeliveryError:
        raise
    except Exception as exc:
        friendly = _friendly_smtp_error(exc)
        detail = f'{friendly} | {type(exc).__name__}: {exc}'
        logger.error('SMTP-отправка не удалась (%s, %s:%s): %s',
                     recipient_email, SMTP_HOST, SMTP_PORT, exc)
        _write_audit(recipient_email, subject, 'failed', detail)
        _log_email(recipient_email, subject, email_type, 'failed', detail)
        raise EmailDeliveryError(friendly, 502, detail=exc) from exc
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:
                try:
                    server.close()
                except Exception:
                    pass

    _write_audit(recipient_email, subject, 'sent')
    _log_email(recipient_email, subject, email_type, 'sent')
    return 'sent'


def send_email(recipient_email, subject, html_body, text_body=None, email_type='GENERAL'):
    """Отправить HTML-письмо. Возвращает 'sent' или поднимает EmailDeliveryError."""
    return _deliver(recipient_email, subject, html_body, text_body, email_type)


def send_test_email(recipient_email, subject=None):
    """Отправить тестовое письмо из админ-панели и вернуть подробный результат."""
    refresh_settings()
    subject = (subject or 'Тестовое письмо АИС БГУИР').strip()[:255]
    body = f"""
      <p style="font-size:15px;line-height:1.6;">Это тестовое письмо из административной панели.</p>
      <p style="font-size:14px;line-height:1.7;">
        Время отправки: <b>{datetime.now().strftime('%d.%m.%Y %H:%M:%S')}</b><br>
        SMTP-сервер: <b>{SMTP_HOST or 'не настроен'}:{SMTP_PORT}</b><br>
        Отправитель: <b>{SMTP_FROM}</b><br>
        Шифрование: <b>{_tls_mode_label()}</b>
      </p>
      <p style="font-size:13px;color:#64748b;">
        Если вы получили это письмо, настройки SMTP корректны и регистрационные коды будут доставляться.
      </p>"""
    try:
        status = _deliver(
            recipient_email, subject,
            _layout('Проверка SMTP', body),
            text_body=(f"Тестовое письмо АИС БГУИР\n"
                       f"Время: {datetime.now().strftime('%d.%m.%Y %H:%M:%S')}\n"
                       f"SMTP: {SMTP_HOST or 'не настроен'}:{SMTP_PORT} ({_tls_mode_label()})"),
            email_type='TEST'
        )
        return {
            'status': status,
            'delivered': True,
            'smtp_configured': is_smtp_configured(),
            'settings': get_smtp_settings(),
            'error': None,
        }
    except EmailDeliveryError as exc:
        return {
            'status': 'failed',
            'delivered': False,
            'smtp_configured': is_smtp_configured(),
            'settings': get_smtp_settings(),
            'error': str(exc),
        }


def _html_to_text(html):
    """Грубое, но безопасное текстовое представление письма для plain-части."""
    import re
    text = re.sub(r'<(script|style)[^>]*>.*?</\1>', '', html, flags=re.S | re.I)
    text = re.sub(r'<br\s*/?>', '\n', text, flags=re.I)
    text = re.sub(r'</(p|div|h[1-6]|tr|li)>', '\n', text, flags=re.I)
    text = re.sub(r'</t[dh]>', ' | ', text, flags=re.I)
    text = re.sub(r'<[^>]+>', '', text)
    text = (text.replace('&nbsp;', ' ').replace('&amp;', '&')
                .replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"'))
    lines = [ln.strip(' |') for ln in text.splitlines()]
    return '\n'.join(ln for ln in lines if ln).strip()


# ==============================================================================
# ПРИКЛАДНЫЕ ПИСЬМА
# ==============================================================================
def send_notification_email(recipient_email, subject, body_text):
    """Совместимый со старым API способ отправки простого текстового письма."""
    html = _layout(subject, f'<p style="font-size:15px;line-height:1.6;">{body_text.replace(chr(10), "<br>")}</p>')
    return send_email(recipient_email, subject, html, text_body=body_text,
                      email_type='NOTIFICATION')


def notify_email_verification(email, name, code, ttl_minutes=15):
    subject = 'Подтверждение адреса электронной почты — АИС БГУИР'
    body = f"""
      <p style="font-size:15px;line-height:1.6;">Здравствуйте, <b>{name}</b>!</p>
      <p style="font-size:15px;line-height:1.6;">
        Для завершения регистрации в АИС Адаптивного обучения введите одноразовый код:
      </p>
      {_code_block(code)}
      <p style="font-size:13px;color:#64748b;">
        Код действует {ttl_minutes} минут и может быть использован только один раз.
        Вход в систему до подтверждения почты запрещён.
      </p>"""
    return send_email(email, subject, _layout('Подтверждение e-mail', body),
                      text_body=(f"Здравствуйте, {name}!\n"
                                 f"Ваш код подтверждения: {code}\n"
                                 f"Код действует {ttl_minutes} минут."),
                      email_type='VERIFY_EMAIL')


def notify_password_reset(email, name, code, ttl_minutes=15):
    subject = 'Сброс пароля — АИС Адаптивного обучения'
    body = f"""
      <p style="font-size:15px;line-height:1.6;">Здравствуйте, <b>{name}</b>!</p>
      <p style="font-size:15px;line-height:1.6;">
        Получен запрос на сброс пароля. Введите код и задайте новый пароль:
      </p>
      {_code_block(code)}
      <p style="font-size:13px;color:#64748b;">
        Код действует {ttl_minutes} минут. Все активные сессии будут завершены после смены пароля.
      </p>"""
    return send_email(email, subject, _layout('Сброс пароля', body),
                      text_body=(f"Здравствуйте, {name}!\n"
                                 f"Код для сброса пароля: {code}\n"
                                 f"Код действует {ttl_minutes} минут."),
                      email_type='PASSWORD_RESET')


def notify_password_changed(email, name):
    subject = 'Пароль изменён — АИС Адаптивного обучения'
    body = f"""
      <p style="font-size:15px;line-height:1.6;">Здравствуйте, <b>{name}</b>!</p>
      <p style="font-size:15px;line-height:1.6;">
        Пароль вашей учётной записи был успешно изменён. Все прежние сессии завершены.
      </p>
      <p style="font-size:13px;color:#64748b;">
        Если это были не вы — немедленно обратитесь к администратору системы.
      </p>"""
    return send_email(email, subject, _layout('Пароль изменён', body),
                      email_type='PASSWORD_CHANGED')


def notify_registration(email, name):
    subject = 'Добро пожаловать в АИС Адаптивного обучения БГУИР'
    body = f"""
      <p style="font-size:15px;line-height:1.6;">Здравствуйте, <b>{name}</b>!</p>
      <p style="font-size:15px;line-height:1.6;">
        Ваша учётная запись подтверждена. Теперь доступны вход в личный кабинет,
        входное адаптивное тестирование и каталог курсов.
      </p>
      <p style="text-align:center;margin:24px 0;">
        <a href="{APP_URL}" style="display:inline-block;padding:12px 22px;background:#2563eb;
           color:#fff;text-decoration:none;border-radius:8px;font-weight:bold;">Перейти в систему</a>
      </p>"""
    return send_email(email, subject, _layout('Добро пожаловать!', body),
                      email_type='WELCOME')


def _items_table(items):
    rows = []
    for item in items or []:
        title = item.get('title') or item.get('course_title') or f"Курс №{item.get('course_id')}"
        price = _money(item.get('price_byn', 0))
        rows.append(
            '<tr>'
            f'<td style="padding:8px 6px;border-bottom:1px solid #e2e8f0;">{title}</td>'
            f'<td style="padding:8px 6px;border-bottom:1px solid #e2e8f0;text-align:right;">{price}</td>'
            '</tr>'
        )
    return ('<table role="presentation" width="100%" style="border-collapse:collapse;font-size:14px;">'
            '<tr><th align="left" style="padding:6px;color:#64748b;">Курс</th>'
            '<th align="right" style="padding:6px;color:#64748b;">Сумма</th></tr>'
            + ''.join(rows) + '</table>')


def notify_order_paid(email, order):
    """
    Чек об оплате заказа.
    order: dict с ключами order_id, items, total_amount_byn, total_amount_original,
           currency_code, discount_percent, bonus_used_byn, bonus_earned_byn.
    """
    order_id = order.get('order_id')
    currency = order.get('currency_code', 'BYN')
    subject = f'Заказ №{order_id} успешно оплачен — АИС БГУИР'

    total_orig = _money(order.get('total_amount_original', 0), currency)
    total_byn = _money(order.get('total_amount_byn', 0), 'BYN')
    lines = [
        f'<p style="font-size:15px;line-height:1.6;">Заказ <b>№{order_id}</b> оплачен, курсы зачислены '
        'в личный кабинет.</p>',
        _items_table(order.get('items')),
        '<div style="margin-top:18px;font-size:14px;">',
    ]
    discount_percent = order.get('discount_percent') or 0
    if discount_percent:
        lines.append(f'<div>Скидка по промокоду: <b>{discount_percent}%</b></div>')
    bonus_used = float(order.get('bonus_used_byn') or 0)
    if bonus_used:
        lines.append(f'<div>Списано бонусов: <b>{_money(bonus_used)}</b></div>')
    lines.append(f'<div style="margin-top:8px;font-size:17px;">Итого оплачено: '
                 f'<b>{total_orig}</b> <span style="color:#64748b;">({total_byn})</span></div>')
    bonus_earned = float(order.get('bonus_earned_byn') or 0)
    if bonus_earned:
        lines.append(f'<div style="margin-top:8px;color:#15803d;">Начислен кэшбэк: '
                     f'<b>+{_money(bonus_earned)}</b></div>')
    lines.append('</div>')

    return send_email(email, subject, _layout(f'Чек по заказу №{order_id}', ''.join(lines)),
                      email_type='ORDER_RECEIPT')


def notify_course_completed(email, course_title, bonus_amount=0):
    subject = f'Курс «{course_title}» завершён — АИС БГУИР'
    bonus_html = ''
    if bonus_amount:
        bonus_html = (f'<p style="font-size:15px;line-height:1.6;color:#15803d;">'
                      f'На бонусный счёт начислено <b>+{_money(bonus_amount)}</b>.</p>')
    body = f"""
      <p style="font-size:15px;line-height:1.6;">
        Вы успешно завершили изучение всех модулей курса <b>«{course_title}»</b>!
      </p>
      {bonus_html}
      <p style="font-size:15px;line-height:1.6;">
        Официальный сертификат в формате PDF доступен в личном кабинете.
      </p>
      <p style="text-align:center;margin:24px 0;">
        <a href="{APP_URL}" style="display:inline-block;padding:12px 22px;background:#2563eb;
           color:#fff;text-decoration:none;border-radius:8px;font-weight:bold;">Открыть личный кабинет</a>
      </p>"""
    return send_email(email, subject, _layout('Курс завершён', body),
                      email_type='COURSE_COMPLETED')


def notify_broadcast(email, name, subject, message):
    """Системная рассылка из админ-панели."""
    safe_message = str(message or '').replace('\n', '<br>')
    body = f"""
      <p style="font-size:15px;line-height:1.6;">Здравствуйте, <b>{name}</b>!</p>
      <div style="font-size:15px;line-height:1.6;">{safe_message}</div>"""
    return send_email(email, subject, _layout(subject, body), text_body=message,
                      email_type='BROADCAST')

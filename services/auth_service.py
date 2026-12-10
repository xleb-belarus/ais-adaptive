"""
Сервис аутентификации, верификации e-mail и управления пользователями.

Чистый SQL (psycopg2), BCrypt, двухэтапная регистрация через OTP-код,
сброс пароля по e-mail, in-memory rate-limiter, аудит действий.
Без ORM и веб-фреймворков.
"""

import os
import re
import hmac
import time
import json
import hashlib
import secrets
import threading
from datetime import datetime, timedelta

import bcrypt

from db.db_manager import execute_query, get_connection, release_connection
from services import email_service

EMAIL_REGEX = re.compile(r'^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$')

OTP_SECRET = os.environ.get('OTP_SECRET', 'ais-bsuir-otp-secret-2026').encode('utf-8')
OTP_TTL_MINUTES = int(os.environ.get('OTP_TTL_MINUTES', '15'))
MAX_OTP_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60

# OTP-код никогда не возвращается в API: он уходит только на e-mail.



class AccountNotVerified(ValueError):
    """Почта не подтверждена — вход запрещён."""

    def __init__(self, email):
        self.email = email
        super().__init__('Подтвердите адрес электронной почты. Код отправлен на e-mail.')


class AccountBlocked(ValueError):
    """Учётная запись заблокирована администратором."""


class RateLimitExceeded(ValueError):
    """Превышено число попыток за окно времени."""


# ==============================================================================
# RATE LIMITER (in-memory, потокобезопасный)
# ==============================================================================
_RATE_BUCKETS = {}
_RATE_LOCK = threading.Lock()


def check_rate_limit(key, limit=5, window_seconds=300):
    """Не более limit попыток за window_seconds с одного ключа (ip/e-mail)."""
    now = time.monotonic()
    with _RATE_LOCK:
        attempts = [t for t in _RATE_BUCKETS.get(key, []) if now - t < window_seconds]
        if len(attempts) >= limit:
            _RATE_BUCKETS[key] = attempts
            raise RateLimitExceeded(
                f'Слишком много попыток. Повторите через {window_seconds // 60} минут.'
            )
        attempts.append(now)
        _RATE_BUCKETS[key] = attempts


def reset_rate_limit(key):
    with _RATE_LOCK:
        _RATE_BUCKETS.pop(key, None)


# ==============================================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ==============================================================================
def normalize_email(email):
    return (email or '').strip().lower()


def _validate_password(raw_password):
    if not raw_password or len(raw_password) < 8:
        raise ValueError('Пароль должен содержать не менее 8 символов.')
    if raw_password.isdigit():
        raise ValueError('Пароль не должен состоять только из цифр.')


def _hash_password(raw_password):
    return bcrypt.hashpw(raw_password.encode('utf-8'), bcrypt.gensalt(12)).decode('utf-8')


def _hash_code(user_id, code):
    payload = f"{user_id}:{code}".encode('utf-8')
    return hmac.new(OTP_SECRET, payload, hashlib.sha256).hexdigest()


def _audit(user_id, action, details):
    try:
        execute_query(
            "INSERT INTO audit_logs (user_id, action, details) VALUES (%s, %s, %s::jsonb);",
            (user_id, action, json.dumps(details, ensure_ascii=False)),
            commit=True
        )
    except Exception:
        pass


def log_activity(user_id, activity_type, ref_id=None, points=1):
    """Записать учебную активность (основа GitHub-heatmap)."""
    try:
        execute_query(
            "INSERT INTO activity_logs (user_id, activity_type, ref_id, points) "
            "VALUES (%s, %s, %s, %s);",
            (user_id, activity_type, ref_id, int(points)),
            commit=True
        )
    except Exception:
        pass


def _issue_code(user_id, purpose, email, full_name):
    """Создать новый OTP-код, погасив предыдущие неиспользованные коды."""
    execute_query(
        "UPDATE verification_codes SET used_at = NOW() "
        "WHERE user_id = %s AND purpose = %s AND used_at IS NULL;",
        (user_id, purpose), commit=True
    )
    code = f"{secrets.randbelow(1000000):06d}"
    expires_at = datetime.now() + timedelta(minutes=OTP_TTL_MINUTES)
    row = execute_query(
        "INSERT INTO verification_codes (user_id, purpose, code_hash, expires_at) "
        "VALUES (%s, %s, %s, %s) RETURNING code_id;",
        (user_id, purpose, _hash_code(user_id, code), expires_at),
        fetch_one=True, commit=True
    )
    code_id = row['code_id']

    try:
        if purpose == 'verify_email':
            email_service.notify_email_verification(email, full_name, code, OTP_TTL_MINUTES)
        else:
            email_service.notify_password_reset(email, full_name, code, OTP_TTL_MINUTES)
    except Exception:
        # Письмо не ушло — код недействителен, удаляем его.
        execute_query("DELETE FROM verification_codes WHERE code_id = %s;",
                      (code_id,), commit=True)
        raise

    _audit(user_id, 'OTP_ISSUED', {'purpose': purpose, 'email': email,
                                   'expires_at': expires_at.isoformat(timespec='seconds')})
    return code


def _check_code(user_id, purpose, code):
    """Проверить OTP-код. При успехе помечает его использованным."""
    code = str(code or '').strip()
    if not code:
        raise ValueError('Введите код из письма.')

    row = execute_query(
        "SELECT code_id, code_hash, attempts, expires_at, used_at "
        "FROM verification_codes WHERE user_id = %s AND purpose = %s "
        "ORDER BY code_id DESC LIMIT 1;",
        (user_id, purpose), fetch_one=True
    )
    if not row or row['used_at']:
        raise ValueError('Код не найден или уже использован. Запросите новый.')
    if row['expires_at'] < datetime.now():
        raise ValueError('Срок действия кода истёк. Запросите новый код.')
    if row['attempts'] >= MAX_OTP_ATTEMPTS:
        raise ValueError('Превышено число попыток ввода кода. Запросите новый.')

    if not hmac.compare_digest(row['code_hash'], _hash_code(user_id, code)):
        execute_query(
            "UPDATE verification_codes SET attempts = attempts + 1 WHERE code_id = %s;",
            (row['code_id'],), commit=True
        )
        raise ValueError('Неверный код подтверждения.')

    execute_query("UPDATE verification_codes SET used_at = NOW() WHERE code_id = %s;",
                  (row['code_id'],), commit=True)
    return True


def _public_user(user):
    """Убрать из строки пользователя секретные поля (session_version нужен для токена)."""
    result = dict(user)
    result.pop('password_hash', None)
    if 'bonus_balance' in result and result['bonus_balance'] is not None:
        result['bonus_balance'] = float(result['bonus_balance'])
    return result


# ==============================================================================
# РЕГИСТРАЦИЯ И ВЕРИФИКАЦИЯ
# ==============================================================================
def register_user(email, raw_password, full_name, role='STUDENT', group_name=None, lang='ru'):
    """
    Создать учётную запись студента (роль всегда STUDENT) и отправить OTP-код.
    Возвращает профиль пользователя. Если письмо не отправлено, регистрация
    откатывается (пользователь удаляется), а EmailDeliveryError пробрасывается.
    """
    email = normalize_email(email)
    full_name = (full_name or '').strip()

    if not EMAIL_REGEX.match(email):
        raise ValueError('Некорректный синтаксис e-mail адреса.')
    if len(full_name) < 2:
        raise ValueError('Укажите ФИО (не менее 2 символов).')
    _validate_password(raw_password)
    if lang not in ('ru', 'en'):
        lang = 'ru'

    existing = execute_query(
        "SELECT user_id, email, full_name, role, preferred_language, is_verified, is_active "
        "FROM users WHERE email = %s;", (email,), fetch_one=True
    )
    if existing:
        if existing['is_verified']:
            raise ValueError(f'Пользователь с адресом {email} уже зарегистрирован.')
        # Аккаунт создан, но почта не подтверждена — повторно отправляем код.
        _issue_code(existing['user_id'], 'verify_email', email, existing['full_name'])
        return _public_user(existing)

    # Роль из тела запроса игнорируется: самостоятельная регистрация = только STUDENT.
    user = execute_query(
        """
        INSERT INTO users (email, password_hash, full_name, role, preferred_language,
                           is_active, is_verified, bonus_balance)
        VALUES (%s, %s, %s, 'STUDENT', %s, TRUE, FALSE, 0)
        RETURNING user_id, email, full_name, role, preferred_language, is_verified;
        """,
        (email, _hash_password(raw_password), full_name, lang),
        fetch_one=True, commit=True
    )
    user_id = user['user_id']

    try:
        execute_query(
            "INSERT INTO students (user_id, group_name) VALUES (%s, %s) "
            "ON CONFLICT (user_id) DO NOTHING;",
            (user_id, group_name or '420604'), commit=True
        )
        _issue_code(user_id, 'verify_email', email, full_name)
    except Exception:
        # Строгая регистрация: без доставленного письма учётная запись не создаётся.
        execute_query("DELETE FROM users WHERE user_id = %s;", (user_id,), commit=True)
        raise

    _audit(user_id, 'USER_REGISTERED', {'email': email, 'role': 'STUDENT', 'verified': False})
    return _public_user(user)


def verify_email(email, code, ip=None):
    """Подтвердить e-mail по OTP-коду. Возвращает профиль пользователя."""
    email = normalize_email(email)
    check_rate_limit(f'verify:{ip}:{email}', limit=5, window_seconds=300)

    user = execute_query(
        "SELECT user_id, email, full_name, role, preferred_language, is_verified, is_active "
        "FROM users WHERE email = %s;", (email,), fetch_one=True
    )
    if not user:
        raise ValueError('Пользователь не найден.')
    if user['is_verified']:
        reset_rate_limit(f'verify:{ip}:{email}')
        return _public_user(user)

    _check_code(user['user_id'], 'verify_email', code)
    execute_query("UPDATE users SET is_verified = TRUE WHERE user_id = %s;",
                  (user['user_id'],), commit=True)

    reset_rate_limit(f'verify:{ip}:{email}')
    _audit(user['user_id'], 'EMAIL_VERIFIED', {'email': email})
    log_activity(user['user_id'], 'REGISTRATION', points=2)
    try:
        email_service.notify_registration(email, user['full_name'])
    except Exception:
        # Приветственное письмо не должно отменять уже подтверждённую почту.
        pass

    # Возвращаем актуальный профиль (включая session_version для сессии)
    return get_user_profile(user['user_id'])


def resend_verification(email):
    """Повторно отправить код подтверждения (не чаще 1 раза в минуту)."""
    email = normalize_email(email)
    check_rate_limit(f'resend:{email}', limit=3, window_seconds=300)

    user = execute_query(
        "SELECT user_id, email, full_name, is_verified FROM users WHERE email = %s;",
        (email,), fetch_one=True
    )
    if not user:
        raise ValueError('Если адрес зарегистрирован, код будет отправлен повторно.')
    if user['is_verified']:
        raise ValueError('Адрес электронной почты уже подтверждён.')

    last = execute_query(
        "SELECT created_at FROM verification_codes "
        "WHERE user_id = %s AND purpose = 'verify_email' "
        "ORDER BY code_id DESC LIMIT 1;",
        (user['user_id'],), fetch_one=True
    )
    if last and last['created_at'] and (datetime.now() - last['created_at']).total_seconds() < OTP_RESEND_COOLDOWN_SECONDS:
        raise ValueError('Повторная отправка возможна не чаще одного раза в минуту.')

    _issue_code(user['user_id'], 'verify_email', email, user['full_name'])
    return True


# ==============================================================================
# ВХОД / ВЫХОД
# ==============================================================================
def authenticate_user(email, raw_password, ip=None):
    """
    Проверить учётные данные. Учитывает блокировку, верификацию и rate-limit.
    Возвращает профиль пользователя (без хэша пароля).
    """
    email = normalize_email(email)
    key = f'login:{ip}:{email}'
    check_rate_limit(key, limit=5, window_seconds=300)

    user = execute_query(
        "SELECT user_id, email, password_hash, full_name, role, preferred_language, "
        "is_active, is_verified, bonus_balance, session_version "
        "FROM users WHERE email = %s;",
        (email,), fetch_one=True
    )
    if not user or not bcrypt.checkpw(raw_password.encode('utf-8'),
                                      user['password_hash'].encode('utf-8')):
        raise ValueError('Неверный адрес электронной почты или пароль.')
    if not user['is_active']:
        raise AccountBlocked('Учётная запись заблокирована администратором.')
    if not user['is_verified']:
        raise AccountNotVerified(email)

    reset_rate_limit(key)
    execute_query("UPDATE users SET last_login_at = NOW() WHERE user_id = %s;",
                  (user['user_id'],), commit=True)
    _audit(user['user_id'], 'USER_LOGIN', {'email': email})
    log_activity(user['user_id'], 'LOGIN')

    return _public_user(user)


def get_user_profile(user_id):
    """Актуальный профиль из БД (роль, блокировка, верификация, бонусы)."""
    user = execute_query(
        "SELECT user_id, email, full_name, role, preferred_language, is_active, "
        "is_verified, bonus_balance, session_version, last_login_at, created_at "
        "FROM users WHERE user_id = %s;",
        (user_id,), fetch_one=True
    )
    return _public_user(user) if user else None


def get_session_user(user_id):
    """
    Пользователь для проверки сессии: None, если аккаунт удалён, заблокирован
    или почта перестала быть подтверждённой.
    """
    user = execute_query(
        "SELECT user_id, email, full_name, role, preferred_language, is_active, "
        "is_verified, session_version, bonus_balance "
        "FROM users WHERE user_id = %s;",
        (user_id,), fetch_one=True
    )
    if not user or not user['is_active'] or not user['is_verified']:
        return None
    return user


# ==============================================================================
# СБРОС ПАРОЛЯ
# ==============================================================================
def request_password_reset(email):
    """Отправить код сброса пароля. Не раскрывает факт существования аккаунта."""
    email = normalize_email(email)
    check_rate_limit(f'forgot:{email}', limit=3, window_seconds=300)

    user = execute_query(
        "SELECT user_id, email, full_name, is_active FROM users WHERE email = %s;",
        (email,), fetch_one=True
    )
    if user and user['is_active']:
        _issue_code(user['user_id'], 'reset_password', email, user['full_name'])
        _audit(user['user_id'], 'PASSWORD_RESET_REQUESTED', {'email': email})
        return True
    return None


def reset_password(email, code, new_password, ip=None):
    """Сменить пароль по OTP-коду. Инвалидирует все активные сессии."""
    email = normalize_email(email)
    check_rate_limit(f'reset:{ip}:{email}', limit=5, window_seconds=300)
    _validate_password(new_password)

    user = execute_query(
        "SELECT user_id, email, full_name FROM users WHERE email = %s;",
        (email,), fetch_one=True
    )
    if not user:
        raise ValueError('Пользователь не найден.')

    _check_code(user['user_id'], 'reset_password', code)
    execute_query(
        "UPDATE users SET password_hash = %s, session_version = session_version + 1 "
        "WHERE user_id = %s;",
        (_hash_password(new_password), user['user_id']), commit=True
    )
    reset_rate_limit(f'reset:{ip}:{email}')
    _audit(user['user_id'], 'PASSWORD_RESET', {'email': email})
    try:
        email_service.notify_password_changed(email, user['full_name'])
    except Exception:
        # Пароль уже изменён; сбой уведомления не откатывает операцию.
        pass
    return True


# ==============================================================================
# УПРАВЛЕНИЕ ПОЛЬЗОВАТЕЛЯМИ (АДМИН)
# ==============================================================================
def update_user_language(user_id, lang):
    if lang not in ('ru', 'en'):
        lang = 'ru'
    execute_query("UPDATE users SET preferred_language = %s WHERE user_id = %s;",
                  (lang, user_id), commit=True)
    return True


USER_SORT_WHITELIST = {
    'user_id': 'u.user_id ASC',
    'email': 'u.email ASC',
    'full_name': 'u.full_name ASC',
    'role': 'u.role ASC',
    'created_at': 'u.created_at DESC',
    'bonus': 'u.bonus_balance DESC',
}


def get_all_users(search=None, role=None, sort_by='user_id'):
    """CRUD-выборка пользователей: поиск ILIKE, фильтр по роли, строгий whitelist сортировки."""
    conditions, params = [], []
    if search:
        conditions.append("(u.email ILIKE %s OR u.full_name ILIKE %s OR COALESCE(s.group_name, '') ILIKE %s)")
        params.extend([f'%{search}%'] * 3)
    if role in ('STUDENT', 'MENTOR', 'ADMIN'):
        conditions.append("u.role = %s")
        params.append(role)
    where = ('WHERE ' + ' AND '.join(conditions)) if conditions else ''
    order = USER_SORT_WHITELIST.get(sort_by, 'u.user_id ASC')

    sql = f"""
        SELECT u.user_id, u.email, u.full_name, u.role, u.preferred_language,
               u.is_active, u.is_verified, u.bonus_balance, u.last_login_at, u.created_at,
               s.group_name, m.position, m.department,
               (SELECT COUNT(*) FROM student_enrollments se WHERE se.student_id = u.user_id) AS enrollments_count
        FROM users u
        LEFT JOIN students s ON u.user_id = s.user_id
        LEFT JOIN mentors m ON u.user_id = m.user_id
        {where}
        ORDER BY {order};
    """
    rows = execute_query(sql, tuple(params), fetch_all=True)
    for row in rows:
        if row['bonus_balance'] is not None:
            row['bonus_balance'] = float(row['bonus_balance'])
    return rows


def toggle_user_active(user_id, admin_id=None):
    res = execute_query(
        "UPDATE users SET is_active = NOT is_active, session_version = session_version + 1 "
        "WHERE user_id = %s RETURNING user_id, is_active;",
        (user_id,), fetch_one=True, commit=True
    )
    if admin_id:
        _audit(admin_id, 'USER_ACTIVITY_TOGGLED',
               {'target_user_id': int(user_id), 'is_active': res['is_active']})
    return res


def change_user_role(user_id, new_role, admin_id=None):
    if new_role not in ('STUDENT', 'MENTOR', 'ADMIN'):
        raise ValueError('Недопустимая роль.')

    res = execute_query(
        "UPDATE users SET role = %s, session_version = session_version + 1 "
        "WHERE user_id = %s RETURNING user_id, role;",
        (new_role, user_id), fetch_one=True, commit=True
    )
    if not res:
        raise ValueError('Пользователь не найден.')

    if new_role == 'STUDENT':
        execute_query(
            "INSERT INTO students (user_id, group_name) VALUES (%s, '420604') "
            "ON CONFLICT (user_id) DO NOTHING;", (user_id,), commit=True)
    elif new_role == 'MENTOR':
        execute_query(
            "INSERT INTO mentors (user_id, position, department, specialization) "
            "VALUES (%s, 'Преподаватель', 'Кафедра ИТАС', 'Информационные системы') "
            "ON CONFLICT (user_id) DO NOTHING;", (user_id,), commit=True)

    if admin_id:
        _audit(admin_id, 'USER_ROLE_CHANGED', {'target_user_id': int(user_id), 'role': new_role})
    return res

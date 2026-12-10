"""
Главный HTTP-сервер АИС Адаптивного обучения (БГУИР, кафедра ИТАС).

Архитектура:
  * стандартная библиотека http.server (ThreadingHTTPServer), без веб-фреймворков;
  * декларативный микро-роутер: таблица маршрутов (regex) + декоратор @route;
  * централизованная проверка прав @route(..., auth=True, roles=[...]);
  * сессии — подписанные HMAC-SHA256 cookies с перепроверкой роли, блокировки,
    подтверждения e-mail и session_version в БД на каждом запросе;
  * чистый SQL через psycopg2, никаких ORM.
"""

import os
import sys


def _load_dotenv():
    """
    Загрузить переменные окружения из файла .env в корне проекта.
    Чистый Python (без сторонних библиотек). Уже заданные переменные
    окружения имеют приоритет и не перезаписываются.
    """
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
    if not os.path.exists(env_path):
        return
    preset = set(os.environ)  # переменные ОС имеют приоритет над файлом
    try:
        with open(env_path, encoding='utf-8-sig') as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith('#'):
                    continue
                if line.startswith('export '):
                    line = line[7:].lstrip()
                if '=' not in line:
                    continue
                key, value = line.split('=', 1)
                key = key.strip()
                # SMTP_* и APP_URL читает services/email_service.py напрямую из .env,
                # чтобы правки файла применялись без перезапуска и без копий в os.environ.
                if key.startswith('SMTP_') or key == 'APP_URL':
                    continue
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                elif '#' in value:
                    head = value.split('#', 1)[0].rstrip()
                    if head:
                        value = head
                if key and key not in preset:
                    os.environ[key] = value
    except OSError:
        # .env необязателен: приложение продолжит работу на переменных окружения.
        pass


_load_dotenv()

import json
import time
import hmac
import base64
import hashlib
import socket
import subprocess
import traceback
import urllib.parse
import re
from datetime import date, datetime
from decimal import Decimal
from http import cookies
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from db.db_manager import initialize_database, execute_query, DB_PORT
from services import auth_service, bonus_service, email_service
from services.auth_service import (
    register_user, authenticate_user, verify_email, resend_verification,
    request_password_reset, reset_password, get_user_profile, get_session_user,
    update_user_language, get_all_users, toggle_user_active, change_user_role,
    AccountNotVerified, AccountBlocked, RateLimitExceeded,
)
from services.adaptive_service import (
    get_competencies, get_levels, update_level_thresholds,
    get_entry_test_for_competency, evaluate_adaptive_test, get_student_test_results
)
from services.course_service import (
    get_courses, get_course_by_id, get_admin_courses, create_course,
    update_course, soft_delete_course
)
from services.course_request_service import (
    create_request as create_course_request,
    list_mentor_requests, list_requests as list_course_requests,
    approve_request as approve_course_request,
    reject_request as reject_course_request,
)
from services.cart_service import (
    add_to_cart, remove_from_cart, clear_cart, get_cart_details,
    get_currencies, update_currency_rate, get_discounts, create_discount
)
from services.order_service import checkout_order, get_order_history, get_all_orders
from services.learning_service import get_student_enrollments, advance_course_progress
from services.analytics_service import (
    get_kpi_metrics, get_competency_level_analytics, get_course_popularity,
    get_recent_audit_logs, get_activity_heatmap, get_student_skills,
    get_student_dashboard,
)
from services.import_export_service import (
    import_questions_from_json, import_questions_from_csv, import_questions_from_xml,
    export_to_csv, export_to_json, export_to_xml
)
from services.report_service import (
    generate_pdf_certificate, generate_grades_excel, generate_analytical_docx
)
from services.email_service import notify_course_completed, notify_broadcast

# ==============================================================================
# СЕССИИ
# ==============================================================================
SESSION_SECRET = os.environ.get('SESSION_SECRET', 'ais-bsuir-itas-2026-session-secret').encode('utf-8')
SESSION_TTL_SECONDS = int(os.environ.get('SESSION_TTL_SECONDS', str(7 * 24 * 3600)))
COOKIE_NAME = 'session_token'

ROLE_STUDENT = 'STUDENT'
ROLE_MENTOR = 'MENTOR'
ROLE_ADMIN = 'ADMIN'


def create_session_token(user):
    """Подписанный stateless-токен. Содержит session_version для отзыва сессий."""
    payload = {
        'user_id': user['user_id'],
        'role': user['role'],
        'ver': int(user.get('session_version') or 0),
        'exp': int(time.time()) + SESSION_TTL_SECONDS,
    }
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    b64 = base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')
    sig = hmac.new(SESSION_SECRET, b64.encode('ascii'), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token):
    if not token or '.' not in token:
        return None
    try:
        b64, sig = token.rsplit('.', 1)
        expected = hmac.new(SESSION_SECRET, b64.encode('ascii'), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(b64 + '=' * (-len(b64) % 4)).decode('utf-8'))
        if int(payload.get('exp', 0)) < time.time():
            return None
        return payload
    except Exception:
        return None


def public_user(user):
    """Профиль для отдачи клиенту (без служебных полей)."""
    if not user:
        return None
    return {k: v for k, v in dict(user).items() if k not in ('password_hash', 'session_version')}


# ==============================================================================
# ОТВЕТЫ И ОШИБКИ
# ==============================================================================
class ApiError(Exception):
    def __init__(self, message, status=400, extra=None):
        self.message = message
        self.status = status
        self.extra = extra or {}
        super().__init__(message)


class JsonResponse:
    def __init__(self, data, status=200, cookie=None):
        self.data = data
        self.status = status
        self.cookie = cookie


class FileResponse:
    def __init__(self, content, content_type, filename=None):
        self.content = content
        self.content_type = content_type
        self.filename = filename


def _jsonable(obj):
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, (datetime, date)):
        return str(obj)
    if isinstance(obj, bytes):
        return obj.decode('utf-8', 'replace')
    return obj


# ==============================================================================
# МИКРО-РОУТЕР: таблица маршрутов + RBAC-декоратор
# ==============================================================================
class Route:
    __slots__ = ('method', 'regex', 'fn', 'auth', 'roles')

    def __init__(self, method, pattern, fn, auth, roles):
        self.method = method
        self.regex = re.compile('^' + pattern + '$')
        self.fn = fn
        self.auth = auth
        self.roles = tuple(roles) if roles else None


ROUTES = []


def route(method, pattern, auth=False, roles=None):
    """
    Декоратор регистрации маршрута.

    @route('GET', r'/api/users', auth=True, roles=[ROLE_ADMIN])
    def h_users(ctx): ...
    """
    def decorator(fn):
        ROUTES.append(Route(method, pattern, fn, auth, roles))
        return fn
    return decorator


class Ctx:
    """Контекст запроса: путь, query-string, JSON-тело, текущий пользователь."""

    __slots__ = ('handler', 'method', 'path', 'query', 'body', 'user', 'ip')

    def __init__(self, handler, method, path, query, body, user, ip):
        self.handler = handler
        self.method = method
        self.path = path
        self.query = query
        self.body = body
        self.user = user
        self.ip = ip

    def q(self, name, default=None):
        values = self.query.get(name)
        return values[0] if values else default

    def qi(self, name, default=None):
        raw = self.q(name)
        if raw is None or raw == '':
            return default
        return int(raw)

    def b(self, name, default=None):
        return self.body.get(name, default)

    def bi(self, name, default=None):
        raw = self.body.get(name)
        if raw is None or raw == '':
            return default
        return int(raw)


# ==============================================================================
# POSTGRESQL: запуск локального кластера без гонок и без удаления postmaster.pid
# ==============================================================================
def _hidden_subprocess_kwargs():
    if os.name != 'nt':
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return {
        'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000),
        'startupinfo': si,
    }


def _port_open(host, port, timeout=0.4):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return s.connect_ex((host, port)) == 0
    except OSError:
        return False


def _pg_tools():
    pg_bin = os.environ.get('PG_BIN') or r'C:\Program Files\PostgreSQL\15\bin'
    return {
        'pg_ctl': os.path.join(pg_bin, 'pg_ctl.exe'),
        'postgres': os.path.join(pg_bin, 'postgres.exe'),
        'initdb': os.path.join(pg_bin, 'initdb.exe'),
    }


def _cluster_dir():
    return os.environ.get('PG_DATA') or r'D:\SCDB\senior-fullstack\db_cluster'


def stop_postgres_cluster():
    """Корректно остановить локальный кластер PostgreSQL (без окон консоли)."""
    tools = _pg_tools()
    cluster_dir = _cluster_dir()
    if os.path.exists(tools['pg_ctl']) and os.path.exists(cluster_dir):
        try:
            subprocess.run(
                [tools['pg_ctl'], '-D', cluster_dir, '-m', 'fast', 'stop'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                **_hidden_subprocess_kwargs()
            )
        except Exception:
            pass


def ensure_postgres_cluster():
    """
    Гарантировать доступность PostgreSQL на DB_PORT.

    Ключевые отличия от прежней версии:
      * НЕ удаляем postmaster.pid вручную — pg_ctl сам безопасно обрабатывает
        устаревший lock-файл, а ручное удаление ломало уже стартующий сервер;
      * одновременный запуск из нескольких копий приложения сериализуется
        именованным мьютексом Windows;
      * готовность определяется реальным TCP-подключением с ожиданием до 120 с.
    """
    import psycopg2
    tools = _pg_tools()
    cluster_dir = _cluster_dir()
    os.environ['PGCLIENTENCODING'] = 'UTF8'
    hidden = _hidden_subprocess_kwargs()

    def can_connect():
        try:
            conn = psycopg2.connect(host='127.0.0.1', port=DB_PORT, user='postgres',
                                    dbname='postgres', client_encoding='UTF8',
                                    connect_timeout=1)
            with conn.cursor() as cur:
                cur.execute('SELECT 1;')
            conn.close()
            return True
        except Exception:
            return False

    def pg_ctl_status():
        if not os.path.exists(tools['pg_ctl']):
            return False
        try:
            res = subprocess.run([tools['pg_ctl'], '-D', cluster_dir, 'status'],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 timeout=15, **hidden)
            return res.returncode == 0
        except Exception:
            return False

    if not can_connect():
        print(f"PostgreSQL на порту {DB_PORT} недоступен — проверяю кластер...")
        if not os.path.exists(cluster_dir):
            print("Инициализация нового кластера данных PostgreSQL...")
            subprocess.run([tools['initdb'], '-D', cluster_dir, '-U', 'postgres',
                            '-A', 'trust', '-E', 'UTF8'], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **hidden)

        ctypes = None
        mutex = None
        if os.name == 'nt':
            import ctypes as _ctypes
            ctypes = _ctypes
            mutex = ctypes.windll.kernel32.CreateMutexW(
                None, False, 'Local\\AIS_AdaptiveLearning_PG_Start')
            ctypes.windll.kernel32.WaitForSingleObject(mutex, 120000)
        try:
            if can_connect():
                print("PostgreSQL уже запущен другим процессом.")
            elif _port_open('127.0.0.1', DB_PORT):
                print("Порт 5433 занят — ожидаю готовности PostgreSQL...")
            elif pg_ctl_status():
                print("Кластер PostgreSQL уже стартует — ожидаю готовности...")
            else:
                log_path = os.path.join(cluster_dir, 'postgres_server.log')
                if os.path.exists(tools['pg_ctl']):
                    subprocess.run([tools['pg_ctl'], '-D', cluster_dir, '-l', log_path,
                                    '-o', f'-p {DB_PORT}', 'start'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **hidden)
                else:
                    log_fp = open(log_path, 'a', encoding='utf-8')
                    subprocess.Popen([tools['postgres'], '-D', cluster_dir, '-p', str(DB_PORT)],
                                     stdout=log_fp, stderr=log_fp, close_fds=True, **hidden)
        finally:
            if ctypes is not None and mutex:
                ctypes.windll.kernel32.ReleaseMutex(mutex)
                ctypes.windll.kernel32.CloseHandle(mutex)

        for _ in range(240):
            if can_connect():
                print(f"PostgreSQL успешно запущен на порту {DB_PORT}.")
                break
            time.sleep(0.5)
        else:
            print(f"Не удалось дождаться PostgreSQL на порту {DB_PORT} за 120 секунд.")

    initialize_database()


# ==============================================================================
# GET-МАРШРУТЫ
# ==============================================================================
@route('GET', r'/api/health')
def h_health(ctx):
    execute_query('SELECT 1;', fetch_one=True)
    return {'status': 'ok', 'db': 'connected',
            'mode': 'vercel' if os.environ.get('VERCEL') else 'local'}


@route('GET', r'/api/auth/me')
def h_me(ctx):
    if not ctx.user:
        return {'user': None, 'authenticated': False}
    profile = get_user_profile(ctx.user['user_id'])
    return {'user': public_user(profile), 'authenticated': True}


@route('GET', r'/api/competencies')
def h_competencies(ctx):
    return get_competencies()


@route('GET', r'/api/levels')
def h_levels(ctx):
    return get_levels()


@route('GET', r'/api/courses')
def h_courses(ctx):
    return get_courses(
        competency_id=ctx.qi('competency_id'),
        level_id=ctx.qi('level_id'),
        search=ctx.q('search'),
        sort_by=ctx.q('sort_by', 'course_id'),
        status=ctx.q('status', 'active'),
    )


@route('GET', r'/api/courses/(?P<course_id>\d+)')
def h_course_detail(ctx, course_id):
    course = get_course_by_id(int(course_id))
    if not course:
        raise ApiError('Курс не найден', 404)
    return course


@route('GET', r'/api/mentor/courses', auth=True, roles=[ROLE_MENTOR])
def h_mentor_courses(ctx):
    """Только собственные курсы ментора (включая черновики), без удалённых."""
    return get_courses(mentor_id=ctx.user['user_id'], status=None)


@route('GET', r'/api/admin/courses', auth=True, roles=[ROLE_ADMIN])
def h_admin_courses(ctx):
    """Все неудалённые курсы для управления из админ-панели."""
    return get_admin_courses(search=ctx.q('search'), status=ctx.q('status') or None)


@route('GET', r'/api/tests/entry/(?P<competency_id>\d+)')
def h_entry_test(ctx, competency_id):
    test = get_entry_test_for_competency(int(competency_id))
    if not test:
        raise ApiError('Входной тест для данной компетенции не найден', 404)
    return test


@route('GET', r'/api/tests/my-results', auth=True)
def h_my_results(ctx):
    return get_student_test_results(ctx.user['user_id'])


@route('GET', r'/api/cart', auth=True)
def h_cart(ctx):
    uid = ctx.user['user_id']
    data = get_cart_details(uid, currency_code=ctx.q('currency', 'BYN'),
                            promo_code=ctx.q('promo'))
    balance = float(bonus_service.get_balance(uid))
    data['bonus_balance'] = balance
    data['max_bonus_byn'] = round(min(balance, data['total_byn']), 2)
    return data


@route('GET', r'/api/orders/my', auth=True)
def h_orders_my(ctx):
    return get_order_history(ctx.user['user_id'])


@route('GET', r'/api/orders/all', auth=True, roles=[ROLE_ADMIN])
def h_orders_all(ctx):
    return get_all_orders()


@route('GET', r'/api/currencies')
def h_currencies(ctx):
    return get_currencies()


@route('GET', r'/api/discounts')
def h_discounts(ctx):
    return get_discounts()


@route('GET', r'/api/learning/my-enrollments', auth=True)
def h_enrollments(ctx):
    return get_student_enrollments(ctx.user['user_id'])


@route('GET', r'/api/users', auth=True, roles=[ROLE_ADMIN])
def h_users(ctx):
    return get_all_users(search=ctx.q('search'), role=ctx.q('role'),
                         sort_by=ctx.q('sort_by', 'user_id'))


@route('GET', r'/api/analytics/kpi', auth=True, roles=[ROLE_ADMIN, ROLE_MENTOR])
def h_kpi(ctx):
    return get_kpi_metrics()


@route('GET', r'/api/analytics/matrix', auth=True, roles=[ROLE_ADMIN, ROLE_MENTOR])
def h_matrix(ctx):
    return get_competency_level_analytics()


@route('GET', r'/api/analytics/popularity', auth=True, roles=[ROLE_ADMIN, ROLE_MENTOR])
def h_popularity(ctx):
    return get_course_popularity()


@route('GET', r'/api/analytics/audit-logs', auth=True, roles=[ROLE_ADMIN])
def h_audit(ctx):
    return get_recent_audit_logs(limit=ctx.qi('limit', 25))


@route('GET', r'/api/admin/email-logs', auth=True, roles=[ROLE_ADMIN])
def h_email_logs(ctx):
    return email_service.get_email_logs(limit=ctx.qi('limit', 100),
                                        status=ctx.q('status'))


@route('GET', r'/api/admin/smtp-status', auth=True, roles=[ROLE_ADMIN])
def h_smtp_status(ctx):
    return email_service.get_smtp_settings()


@route('POST', r'/api/admin/test-email', auth=True, roles=[ROLE_ADMIN])
def h_test_email(ctx):
    recipient = (ctx.b('recipient') or ctx.user['email'] or '').strip()
    if not recipient:
        raise ApiError('Укажите адрес получателя тестового письма')
    result = email_service.send_test_email(recipient, ctx.b('subject'))
    if not result.get('delivered'):
        raise ApiError(result.get('error') or 'Не удалось отправить тестовое письмо. '
                       'Проверьте настройки SMTP в файле .env.', 502)
    return {'success': True, **result}


@route('GET', r'/api/admin/course-requests', auth=True, roles=[ROLE_ADMIN])
def h_course_requests(ctx):
    return list_course_requests(status=ctx.q('status', 'PENDING'))


@route('POST', r'/api/admin/course-requests/(?P<request_id>\d+)/approve',
       auth=True, roles=[ROLE_ADMIN])
def h_course_request_approve(ctx, request_id):
    return {'success': True,
            'request': approve_course_request(int(request_id), ctx.user['user_id'],
                                              ctx.b('comment'))}


@route('POST', r'/api/admin/course-requests/(?P<request_id>\d+)/reject',
       auth=True, roles=[ROLE_ADMIN])
def h_course_request_reject(ctx, request_id):
    return {'success': True,
            'request': reject_course_request(int(request_id), ctx.user['user_id'],
                                             ctx.b('comment'))}


@route('GET', r'/api/mentor/course-requests', auth=True, roles=[ROLE_MENTOR])
def h_mentor_course_requests(ctx):
    return list_mentor_requests(ctx.user['user_id'])


@route('GET', r'/api/analytics/heatmap/(?P<student_id>\d+)', auth=True,
       roles=[ROLE_ADMIN, ROLE_MENTOR])
def h_heatmap_admin(ctx, student_id):
    return get_activity_heatmap(int(student_id), days=ctx.qi('days', 365))


# --------------------------- ЛИЧНЫЙ КАБИНЕТ СТУДЕНТА --------------------------
@route('GET', r'/api/student/dashboard', auth=True, roles=[ROLE_STUDENT])
def h_student_dashboard(ctx):
    return get_student_dashboard(ctx.user['user_id'])


@route('GET', r'/api/student/bonus', auth=True, roles=[ROLE_STUDENT])
def h_student_bonus(ctx):
    uid = ctx.user['user_id']
    return {'balance': float(bonus_service.get_balance(uid)),
            'transactions': bonus_service.list_transactions(uid, limit=ctx.qi('limit', 50))}


@route('GET', r'/api/student/activity-heatmap', auth=True, roles=[ROLE_STUDENT])
def h_student_heatmap(ctx):
    return get_activity_heatmap(ctx.user['user_id'], days=ctx.qi('days', 365))


@route('GET', r'/api/student/skills', auth=True, roles=[ROLE_STUDENT])
def h_student_skills(ctx):
    return get_student_skills(ctx.user['user_id'])


# ------------------------------- ОТЧЁТЫ / ЭКСПОРТ -----------------------------
@route('GET', r'/api/reports/certificate/(?P<course_id>\d+)', auth=True, roles=[ROLE_STUDENT])
def h_certificate(ctx, course_id):
    uid = ctx.user['user_id']
    enrollment = execute_query("""
        SELECT se.status, c.title
        FROM student_enrollments se
        JOIN courses c ON se.course_id = c.course_id
        WHERE se.student_id = %s AND se.course_id = %s;
    """, (uid, int(course_id)), fetch_one=True)
    if not enrollment:
        raise ApiError('Вы не зачислены на этот курс', 403)
    if enrollment['status'] != 'completed':
        raise ApiError('Сертификат доступен только после полного завершения курса', 403)
    profile = get_user_profile(uid)
    pdf_bytes = generate_pdf_certificate(profile['full_name'], enrollment['title'])
    return FileResponse(pdf_bytes, 'application/pdf', f'certificate_course_{course_id}.pdf')


@route('GET', r'/api/reports/excel', auth=True, roles=[ROLE_ADMIN])
def h_report_excel(ctx):
    return FileResponse(generate_grades_excel(),
                        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        'grades_report.xlsx')


@route('GET', r'/api/reports/word', auth=True, roles=[ROLE_ADMIN])
def h_report_word(ctx):
    return FileResponse(generate_analytical_docx(),
                        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                        'analytical_report.docx')


@route('GET', r'/api/export/(?P<fmt>csv|json|xml)', auth=True, roles=[ROLE_ADMIN])
def h_export(ctx, fmt):
    if fmt == 'csv':
        return FileResponse(export_to_csv(), 'text/csv; charset=utf-8', 'students_grades.csv')
    if fmt == 'json':
        return FileResponse(export_to_json(), 'application/json; charset=utf-8', 'students_grades.json')
    return FileResponse(export_to_xml(), 'application/xml; charset=utf-8', 'students_grades.xml')


# ==============================================================================
# POST-МАРШРУТЫ
# ==============================================================================
@route('POST', r'/api/auth/register')
def h_register(ctx):
    user = register_user(
        ctx.b('email', ''), ctx.b('password', ''), ctx.b('full_name', ''),
        role=ROLE_STUDENT,
        group_name=ctx.b('group_name'),
        lang=ctx.b('lang', 'ru'),
    )
    return JsonResponse({
        'success': True,
        'verification_required': True,
        'user': public_user(user),
        'message': 'Регистрация создана. Мы отправили 6-значный код на указанный e-mail.',
    }, status=201)


@route('POST', r'/api/auth/login')
def h_login(ctx):
    user = authenticate_user(ctx.b('email', ''), ctx.b('password', ''), ip=ctx.ip)
    token = create_session_token(user)
    return JsonResponse({'success': True, 'user': public_user(user)}, cookie=token)


@route('POST', r'/api/auth/verify-email')
def h_verify_email(ctx):
    user = verify_email(ctx.b('email', ''), ctx.b('code', ''), ip=ctx.ip)
    token = create_session_token(user)
    return JsonResponse({'success': True, 'user': public_user(user),
                         'message': 'Адрес электронной почты подтверждён.'}, cookie=token)


@route('POST', r'/api/auth/resend-verification')
def h_resend(ctx):
    resend_verification(ctx.b('email', ''))
    return {'success': True, 'message': 'Код отправлен повторно на e-mail.'}


@route('POST', r'/api/auth/forgot-password')
def h_forgot(ctx):
    # Единый ответ до проверки существования аккаунта: не раскрываем e-mail.
    request_password_reset(ctx.b('email', ''))
    return {'success': True,
            'message': 'Если адрес зарегистрирован, код сброса пароля отправлен на e-mail.'}


@route('POST', r'/api/auth/reset-password')
def h_reset(ctx):
    reset_password(ctx.b('email', ''), ctx.b('code', ''), ctx.b('new_password', ''), ip=ctx.ip)
    return {'success': True, 'message': 'Пароль изменён. Войдите с новым паролем.'}


@route('POST', r'/api/auth/logout')
def h_logout(ctx):
    return JsonResponse({'success': True}, cookie='')


@route('POST', r'/api/auth/lang')
def h_lang(ctx):
    lang = ctx.b('lang', 'ru')
    if not ctx.user:
        return {'success': True, 'lang': lang}
    update_user_language(ctx.user['user_id'], lang)
    user = dict(ctx.user)
    user['preferred_language'] = lang
    return JsonResponse({'success': True, 'lang': lang}, cookie=create_session_token(user))


@route('POST', r'/api/tests/evaluate', auth=True)
def h_evaluate(ctx):
    test_id = ctx.bi('test_id')
    if not test_id:
        raise ApiError('Не указан идентификатор теста')
    return evaluate_adaptive_test(ctx.user['user_id'], test_id, ctx.b('answers', {}) or {})


@route('POST', r'/api/cart/add', auth=True)
def h_cart_add(ctx):
    course_id = ctx.bi('course_id')
    if not course_id:
        raise ApiError('Не указан курс')
    return {'success': True, 'added': add_to_cart(ctx.user['user_id'], course_id)}


@route('POST', r'/api/cart/remove', auth=True)
def h_cart_remove(ctx):
    course_id = ctx.bi('course_id')
    return {'success': True, 'removed': remove_from_cart(ctx.user['user_id'], course_id)}


@route('POST', r'/api/cart/clear', auth=True)
def h_cart_clear(ctx):
    clear_cart(ctx.user['user_id'])
    return {'success': True}


@route('POST', r'/api/cart/checkout', auth=True)
def h_checkout(ctx):
    order = checkout_order(
        ctx.user['user_id'],
        promo_code=ctx.b('promo_code'),
        currency_code=ctx.b('currency_code', 'BYN'),
        use_bonus_byn=ctx.b('use_bonus_byn'),
    )
    return {'success': True, 'order': order}


@route('POST', r'/api/learning/advance', auth=True)
def h_advance(ctx):
    course_id = ctx.bi('course_id')
    if not course_id:
        raise ApiError('Не указан курс')
    res = advance_course_progress(ctx.user['user_id'], course_id)
    if res.get('status') == 'completed':
        # Письмо не должно откатывать уже сохранённый прогресс курса.
        try:
            notify_course_completed(ctx.user['email'], res.get('course_title', 'Курс'),
                                    res.get('bonus_awarded', 0))
            res['completion_email_sent'] = True
        except Exception:
            res['completion_email_sent'] = False
    return res


def _resolve_mentor_id(ctx):
    """Курс может создать ментор (сам) или админ (за любого ментора)."""
    if ctx.user['role'] == ROLE_MENTOR:
        row = execute_query("SELECT user_id FROM mentors WHERE user_id = %s;",
                            (ctx.user['user_id'],), fetch_one=True)
        if row:
            return ctx.user['user_id']
    mentor_id = ctx.bi('mentor_id')
    if mentor_id:
        row = execute_query("SELECT user_id FROM mentors WHERE user_id = %s;",
                            (mentor_id,), fetch_one=True)
        if row:
            return mentor_id
        raise ApiError('Указанный ментор не найден')
    row = execute_query("SELECT user_id FROM mentors ORDER BY user_id LIMIT 1;", fetch_one=True)
    if not row:
        raise ApiError('В системе нет ни одного ментора — создайте его перед добавлением курса')
    return row['user_id']


@route('POST', r'/api/courses', auth=True, roles=[ROLE_MENTOR, ROLE_ADMIN])
def h_course_create(ctx):
    if not (ctx.b('title') or '').strip():
        raise ApiError('Укажите название курса')
    try:
        price = float(ctx.b('price_byn', 100.0))
    except (TypeError, ValueError):
        raise ApiError('Некорректная стоимость курса')
    if price < 0:
        raise ApiError('Стоимость курса не может быть отрицательной')
    course_id = create_course(
        title=ctx.b('title'),
        description=ctx.b('description', ''),
        competency_id=ctx.bi('competency_id', 1),
        level_id=ctx.bi('level_id', 1),
        mentor_id=_resolve_mentor_id(ctx),
        price_byn=price,
        modules=ctx.b('modules', []) or [],
    )
    return {'success': True, 'course_id': course_id}


@route('POST', r'/api/mentor/course-requests', auth=True, roles=[ROLE_MENTOR])
def h_mentor_request_create(ctx):
    request = create_course_request(
        ctx.bi('course_id'), ctx.user['user_id'],
        ctx.b('request_type'), ctx.b('proposed_data'), ctx.b('reason')
    )
    return {'success': True, 'request': request}


@route('POST', r'/api/users/toggle-active', auth=True, roles=[ROLE_ADMIN])
def h_toggle_user(ctx):
    uid = ctx.bi('user_id')
    if uid == ctx.user['user_id']:
        raise ApiError('Нельзя заблокировать собственную учётную запись')
    return {'success': True, 'result': toggle_user_active(uid, admin_id=ctx.user['user_id'])}


@route('POST', r'/api/users/change-role', auth=True, roles=[ROLE_ADMIN])
def h_change_role(ctx):
    uid = ctx.bi('user_id')
    if uid == ctx.user['user_id']:
        raise ApiError('Нельзя изменить роль собственной учётной записи')
    return {'success': True,
            'result': change_user_role(uid, ctx.b('role'), admin_id=ctx.user['user_id'])}


@route('POST', r'/api/discounts', auth=True, roles=[ROLE_ADMIN])
def h_create_discount(ctx):
    return {'success': True, 'discount': create_discount(
        ctx.b('promo_code', ''), int(ctx.b('discount_percent', 0)),
        ctx.b('valid_from', '2026-01-01'), ctx.b('valid_to', '2027-12-31'))}


@route('POST', r'/api/import/questions/(?P<test_id>\d+)', auth=True,
       roles=[ROLE_ADMIN, ROLE_MENTOR])
def h_import_questions(ctx, test_id):
    fmt = str(ctx.b('format', 'json')).lower()
    content = ctx.b('content', '')
    if fmt == 'json':
        count = import_questions_from_json(int(test_id), content)
    elif fmt == 'csv':
        count = import_questions_from_csv(int(test_id), content)
    elif fmt == 'xml':
        count = import_questions_from_xml(int(test_id), content)
    else:
        raise ApiError('Неизвестный формат импорта', 400)
    return {'success': True, 'imported_count': count}


@route('POST', r'/api/admin/broadcast', auth=True, roles=[ROLE_ADMIN])
def h_broadcast(ctx):
    subject = (ctx.b('subject') or '').strip()
    message = (ctx.b('message') or '').strip()
    if not subject or not message:
        raise ApiError('Укажите тему и текст рассылки')
    if not email_service.is_smtp_configured():
        error = ('Отправка писем не настроена: заполните SMTP_HOST, SMTP_PORT, SMTP_USER, '
                 'SMTP_PASSWORD и SMTP_FROM в файле .env.')
        email_service.log_delivery_failure('', subject, 'BROADCAST', error)
        raise ApiError(error, 503)
    recipients = execute_query(
        "SELECT user_id, email, full_name FROM users WHERE is_active = TRUE AND is_verified = TRUE;",
        fetch_all=True)
    sent = 0
    failed = 0
    for row in recipients:
        try:
            notify_broadcast(row['email'], row['full_name'], subject, message)
            sent += 1
        except Exception:
            failed += 1
    execute_query(
        "INSERT INTO audit_logs (user_id, action, details) VALUES (%s, 'SYSTEM_BROADCAST', %s::jsonb);",
        (ctx.user['user_id'], json.dumps({'subject': subject, 'sent': sent,
                                          'failed': failed, 'total': len(recipients)},
                                         ensure_ascii=False)),
        commit=True)
    return {'success': True, 'sent': sent, 'failed': failed, 'total': len(recipients)}


@route('POST', r'/api/admin/bonus-adjust', auth=True, roles=[ROLE_ADMIN])
def h_bonus_adjust(ctx):
    student_id = ctx.bi('student_id')
    amount = ctx.b('amount')
    if not student_id or amount in (None, ''):
        raise ApiError('Укажите студента и сумму')
    balance = bonus_service.adjust(student_id, amount, ctx.b('comment', ''),
                                   admin_id=ctx.user['user_id'])
    return {'success': True, 'balance': float(balance)}


# ==============================================================================
# PUT / DELETE
# ==============================================================================
@route('PUT', r'/api/levels/(?P<level_id>\d+)', auth=True, roles=[ROLE_ADMIN])
def h_update_level(ctx, level_id):
    return {'success': True, 'level': update_level_thresholds(
        int(level_id), int(ctx.b('min_percent')), int(ctx.b('max_percent')))}


@route('PUT', r'/api/currencies/(?P<code>[A-Za-z]{3})', auth=True, roles=[ROLE_ADMIN])
def h_update_currency(ctx, code):
    return {'success': True,
            'currency': update_currency_rate(code.upper(), float(ctx.b('rate')))}


@route('PUT', r'/api/courses/(?P<course_id>\d+)', auth=True, roles=[ROLE_ADMIN])
def h_course_update(ctx, course_id):
    """Прямое редактирование доступно только администратору."""
    def has(key):
        return key in ctx.body

    course = update_course(
        int(course_id),
        title=ctx.b('title') if has('title') else None,
        description=ctx.b('description') if has('description') else None,
        price_byn=ctx.b('price_byn') if has('price_byn') else None,
        status=ctx.b('status') if has('status') else None,
        competency_id=ctx.b('competency_id') if has('competency_id') else None,
        level_id=ctx.b('level_id') if has('level_id') else None,
        modules=ctx.b('modules') if has('modules') else None,
    )
    execute_query(
        "INSERT INTO audit_logs (user_id, action, details) VALUES (%s, 'COURSE_UPDATED', %s::jsonb);",
        (ctx.user['user_id'], json.dumps({'course_id': int(course_id)}, ensure_ascii=False)),
        commit=True
    )
    return {'success': True, 'course': course}


@route('PUT', r'/api/users/(?P<user_id>\d+)', auth=True, roles=[ROLE_ADMIN])
def h_user_update(ctx, user_id):
    uid = int(user_id)
    full_name = ctx.b('full_name')
    group_name = ctx.b('group_name')
    if full_name:
        execute_query("UPDATE users SET full_name = %s WHERE user_id = %s;",
                      (full_name.strip(), uid), commit=True)
    if group_name:
        execute_query("UPDATE students SET group_name = %s WHERE user_id = %s;",
                      (group_name, uid), commit=True)
    execute_query("INSERT INTO audit_logs (user_id, action, details) VALUES (%s, 'USER_UPDATED', %s::jsonb);",
                  (ctx.user['user_id'], json.dumps({'target_user_id': uid}, ensure_ascii=False)),
                  commit=True)
    return {'success': True, 'user': public_user(get_user_profile(uid))}


@route('DELETE', r'/api/courses/(?P<course_id>\d+)', auth=True, roles=[ROLE_ADMIN])
def h_course_delete(ctx, course_id):
    """Мягкое удаление: история заказов и сертификаты сохраняются."""
    result = soft_delete_course(int(course_id))
    # Прямое удаление администратора закрывает все ожидающие заявки по курсу.
    execute_query(
        "UPDATE course_requests SET status = 'REJECTED', "
        "admin_comment = COALESCE(NULLIF(admin_comment, ''), %s), "
        "resolved_by = %s, resolved_at = NOW() "
        "WHERE course_id = %s AND status = 'PENDING';",
        ('Курс удалён администратором', ctx.user['user_id'], int(course_id)),
        commit=True
    )
    execute_query(
        "INSERT INTO audit_logs (user_id, action, details) VALUES (%s, 'COURSE_SOFT_DELETED', %s::jsonb);",
        (ctx.user['user_id'], json.dumps({'course_id': int(course_id)}, ensure_ascii=False)),
        commit=True
    )
    return {'success': True, 'deleted': int(course_id), 'soft_deleted': True,
            'course': result}


@route('DELETE', r'/api/users/(?P<user_id>\d+)', auth=True, roles=[ROLE_ADMIN])
def h_user_delete(ctx, user_id):
    uid = int(user_id)
    if uid == ctx.user['user_id']:
        raise ApiError('Нельзя удалить собственную учётную запись')
    execute_query(
        "UPDATE users SET is_active = FALSE, session_version = session_version + 1 WHERE user_id = %s;",
        (uid,), commit=True)
    execute_query("INSERT INTO audit_logs (user_id, action, details) VALUES (%s, 'USER_DEACTIVATED', %s::jsonb);",
                  (ctx.user['user_id'], json.dumps({'target_user_id': uid}, ensure_ascii=False)),
                  commit=True)
    return {'success': True, 'deactivated': uid}


# ==============================================================================
# HTTP-ОБРАБОТЧИК
# ==============================================================================
_COOKIE_UNSET = object()


class AdaptiveAppHandler(BaseHTTPRequestHandler):
    server_version = 'AIS-BGUIR/2.0'
    sys_version = ''
    protocol_version = 'HTTP/1.0'
    # Таймаут сокета: «залипший» клиент не держит обработчик бесконечно.
    timeout = 60

    # ------------------------------- УТИЛИТЫ -------------------------------
    def _send_common_headers(self):
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'SAMEORIGIN')
        self.send_header('Referrer-Policy', 'strict-origin-when-cross-origin')

    def _cookie_header(self, value):
        secure = '; Secure' if os.environ.get('VERCEL') else ''
        if value == '':
            return (f'{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax{secure}; '
                    'Expires=Thu, 01 Jan 1970 00:00:00 GMT; Max-Age=0')
        return f'{COOKIE_NAME}={value}; Path=/; HttpOnly; SameSite=Lax{secure}'

    def send_json(self, data, status=200, cookie=_COOKIE_UNSET):
        payload = json.dumps(_jsonable(data), ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self._send_common_headers()
        if cookie is not _COOKIE_UNSET:
            self.send_header('Set-Cookie', self._cookie_header(cookie))
        self.end_headers()
        self.wfile.write(payload)

    def send_file(self, content, content_type, filename=None):
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(content)))
        if filename:
            safe_name = urllib.parse.quote(filename)
            self.send_header('Content-Disposition',
                             f"attachment; filename=\"{safe_name}\"; filename*=UTF-8''{safe_name}")
        self._send_common_headers()
        self.end_headers()
        self.wfile.write(content)

    def send_api_error(self, message, status=400, extra=None, clear_cookie=False):
        body = {'error': str(message), 'success': False}
        if extra:
            body.update(extra)
        self.send_json(body, status=status, cookie=('' if clear_cookie else _COOKIE_UNSET))

    # ------------------------------ РОУТИНГ -------------------------------
    def _read_body(self, method):
        if method not in ('POST', 'PUT', 'PATCH', 'DELETE'):
            return {}
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > 5 * 1024 * 1024:
            raise ApiError('Слишком большой размер запроса', 413)
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode('utf-8'))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _resolve_user(self):
        header = self.headers.get('Cookie')
        if not header:
            return None, False
        try:
            jar = cookies.SimpleCookie()
            jar.load(header)
            morsel = jar.get(COOKIE_NAME)
        except Exception:
            return None, False
        if not morsel or not morsel.value:
            return None, False

        payload = verify_session_token(morsel.value)
        if not payload:
            return None, True
        user = get_session_user(payload.get('user_id'))
        if not user:
            return None, True
        if int(payload.get('ver', 0)) != int(user.get('session_version') or 0):
            return None, True  # сессия отозвана (смена пароля/роли/блокировка)
        return user, False

    def _dispatch(self, method):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        ip = (self.headers.get('X-Forwarded-For') or
              (self.client_address[0] if self.client_address else '')).split(',')[0].strip()

        try:
            body = self._read_body(method)
        except ApiError as exc:
            return self.send_api_error(exc.message, exc.status)

        user, invalid_session = self._resolve_user()
        ctx = Ctx(self, method, path, query, body, user, ip)

        for rt in ROUTES:
            if rt.method != method:
                continue
            match = rt.regex.match(path)
            if not match:
                continue

            if rt.auth and not ctx.user:
                return self.send_api_error(
                    'Требуется авторизация',
                    401 if not invalid_session else 401,
                    extra={'needs_login': True},
                    clear_cookie=invalid_session,
                )
            if rt.roles and ctx.user['role'] not in rt.roles:
                return self.send_api_error('Доступ запрещён', 403)

            try:
                result = rt.fn(ctx, **match.groupdict())
            except ApiError as exc:
                return self.send_api_error(exc.message, exc.status, exc.extra, clear_cookie=invalid_session)
            except RateLimitExceeded as exc:
                return self.send_api_error(str(exc), 429)
            except AccountNotVerified as exc:
                return self.send_api_error(str(exc), 403,
                                           {'needs_verification': True, 'email': exc.email})
            except AccountBlocked as exc:
                return self.send_api_error(str(exc), 403)
            except email_service.EmailDeliveryError as exc:
                return self.send_api_error(str(exc), getattr(exc, 'http_status', 502))
            except ValueError as exc:
                return self.send_api_error(str(exc), 400)
            except Exception as exc:
                traceback.print_exc()
                return self.send_api_error(f'Внутренняя ошибка сервера: {exc}', 500)

            if isinstance(result, FileResponse):
                return self.send_file(result.content, result.content_type, result.filename)
            if isinstance(result, JsonResponse):
                return self.send_json(result.data, status=result.status,
                                      cookie=result.cookie if result.cookie is not None else _COOKIE_UNSET)
            return self.send_json(result)

        # Статика и SPA-роутинг
        if method == 'GET' and not path.startswith('/api/'):
            return self._serve_static(path)

        if method == 'GET':
            return self.send_api_error('Маршрут не найден', 404, clear_cookie=invalid_session)
        return self.send_api_error('Маршрут не найден', 404, clear_cookie=invalid_session)

    def do_GET(self):
        self._dispatch('GET')

    def do_POST(self):
        self._dispatch('POST')

    def do_PUT(self):
        self._dispatch('PUT')

    def do_DELETE(self):
        self._dispatch('DELETE')

    # ------------------------------ СТАТИКА -------------------------------
    def _serve_static(self, path):
        static_root = os.path.normpath(os.path.join(BASE_DIR, 'static'))
        rel = path.lstrip('/') or 'index.html'
        candidate = os.path.normpath(os.path.join(static_root, rel))
        if not candidate.startswith(static_root + os.sep):
            candidate = os.path.join(static_root, 'index.html')

        if not os.path.isfile(candidate):
            candidate = os.path.join(static_root, 'index.html')
        if not os.path.isfile(candidate):
            return self.send_api_error('Файл не найден', 404)

        content_types = {
            '.html': 'text/html; charset=utf-8',
            '.css': 'text/css; charset=utf-8',
            '.js': 'application/javascript; charset=utf-8',
            '.json': 'application/json; charset=utf-8',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.svg': 'image/svg+xml',
            '.ico': 'image/x-icon',
            '.woff': 'font/woff',
            '.woff2': 'font/woff2',
            '.map': 'application/json; charset=utf-8',
        }
        ext = os.path.splitext(candidate)[1].lower()
        ctype = content_types.get(ext, 'application/octet-stream')
        try:
            with open(candidate, 'rb') as fh:
                data = fh.read()
        except OSError:
            return self.send_api_error('Файл не найден', 404)

        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        if ext == '.html':
            self.send_header('Cache-Control', 'no-cache')
        self._send_common_headers()
        self.end_headers()
        self.wfile.write(data)


# ==============================================================================
# ЗАПУСК
# ==============================================================================
def run_server(port=8000):
    print('=' * 70)
    print('  АИС АДАПТИВНОГО ОБУЧЕНИЯ (БГУИР, кафедра ИТАС, 2026)')
    print('  СУБД: PostgreSQL 15 (чистый SQL, без ORM)')
    print('  HTTP: ThreadingHTTPServer + декларативный микро-роутер')
    print('=' * 70)

    ensure_postgres_cluster()

    httpd = ThreadingHTTPServer(('0.0.0.0', port), AdaptiveAppHandler)
    httpd.daemon_threads = True
    print(f"\nВеб-приложение запущено: http://localhost:{port}")
    print('  Остановка: Ctrl+C или пункт трея «Остановить сервер и БД».')
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\nОстановка сервера...')
    finally:
        httpd.server_close()


if __name__ == '__main__':
    run_server(int(os.environ.get('PORT', 8000)))

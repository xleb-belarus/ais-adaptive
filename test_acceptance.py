"""
Автоматический приёмочный тест АИС Адаптивного обучения (без внешних зависимостей).

Запуск:  python test_acceptance.py

Тест сам поднимает локальный fake-SMTP и отдельный экземпляр сервера на свободном
порту, поэтому проверяет строгую реальную отправку писем: OTP-код берётся из
фактически полученного письма, а не из ответа API.

Покрывает: RBAC, двухэтапную регистрацию, OTP, сброс пароля, rate-limit,
идемпотентность импорта, бонусы, checkout, сертификат, отчёты, heatmap,
мягкое удаление курсов, заявки менторов и журнал email_logs.
"""

import email
import http.cookiejar
import json
import os
import random
import re
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BASE = None
PASSED, FAILED = [], []
RECEIVED = []


def check(name, condition, detail=''):
    if condition:
        PASSED.append(name)
        print(f'  [OK]   {name}')
    else:
        FAILED.append(f'{name} :: {detail}')
        print(f'  [FAIL] {name} :: {detail}')


# ==============================================================================
# FAKE SMTP: принимает реальные письма от smtplib и сохраняет их
# ==============================================================================
class SMTPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b'220 localhost ESMTP acceptance-test\r\n')
        while True:
            line = self.rfile.readline()
            if not line:
                break
            command = line.decode('utf-8', 'replace').strip()
            upper = command.upper()

            if upper.startswith('EHLO') or upper.startswith('HELO'):
                self.wfile.write(b'250-localhost\r\n250-SIZE 10485760\r\n250 HELP\r\n')
            elif upper.startswith('MAIL FROM') or upper.startswith('RCPT TO'):
                self.wfile.write(b'250 OK\r\n')
            elif upper.startswith('DATA'):
                self.wfile.write(b'354 End data with <CR><LF>.<CR><LF>\r\n')
                chunks = []
                while True:
                    data_line = self.rfile.readline()
                    if not data_line or data_line in (b'.\r\n', b'.\n', b'.'):
                        break
                    if data_line.startswith(b'..'):
                        data_line = data_line[1:]
                    chunks.append(data_line)
                RECEIVED.append(b''.join(chunks))
                self.wfile.write(b'250 OK queued\r\n')
            elif upper.startswith('QUIT'):
                self.wfile.write(b'221 Bye\r\n')
                break
            elif upper.startswith('RSET') or upper.startswith('NOOP'):
                self.wfile.write(b'250 OK\r\n')
            else:
                self.wfile.write(b'250 OK\r\n')


class ThreadingTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def message_text(raw):
    msg = email.message_from_bytes(raw)
    parts = []
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == 'text/plain':
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or 'utf-8'
                    parts.append(payload.decode(charset, 'replace'))
    else:
        payload = msg.get_payload(decode=True) or b''
        charset = msg.get_content_charset() or 'utf-8'
        parts.append(payload.decode(charset, 'replace'))
    return '\n'.join(parts)


def wait_for_code(recipient, timeout=20):
    """Дождаться реального письма и извлечь 6-значный OTP из text/plain части."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for raw in reversed(list(RECEIVED)):
            msg = email.message_from_bytes(raw)
            to_header = str(msg.get('To') or '')
            if recipient.lower() not in to_header.lower():
                continue
            match = re.search(r'(?<!\d)(\d{6})(?!\d)', message_text(raw))
            if match:
                return match.group(1)
        time.sleep(0.2)
    raise AssertionError(f'Письмо с кодом для {recipient} не получено за {timeout} с')


# ==============================================================================
# ТЕСТОВОЕ ОКРУЖЕНИЕ
# ==============================================================================
def start_environment():
    global BASE
    smtp_port = find_free_port()
    smtp_server = ThreadingTCPServer(('127.0.0.1', smtp_port), SMTPHandler)
    threading.Thread(target=smtp_server.serve_forever, daemon=True).start()

    app_port = find_free_port()
    BASE = f'http://127.0.0.1:{app_port}'

    env = os.environ.copy()
    env.update({
        'PORT': str(app_port),
        'SMTP_HOST': '127.0.0.1',
        'SMTP_PORT': str(smtp_port),
        'SMTP_USER': '',
        'SMTP_PASSWORD': '',
        'SMTP_USE_TLS': 'false',
        'SMTP_FROM': 'noreply@ais-test.local',
        'SMTP_FROM_NAME': 'AIS Acceptance Test',
        'APP_URL': BASE,
        'PYTHONIOENCODING': 'utf-8',
    })
    process = subprocess.Popen(
        [sys.executable, 'server.py'], cwd=BASE_DIR, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    deadline = time.time() + 120
    while time.time() < deadline:
        if process.poll() is not None:
            smtp_server.shutdown()
            raise RuntimeError('Тестовый сервер завершился при старте')
        try:
            with urllib.request.urlopen(BASE + '/api/health', timeout=2) as resp:
                if resp.status == 200:
                    return process, smtp_server
        except Exception:
            time.sleep(0.5)

    process.terminate()
    smtp_server.shutdown()
    raise RuntimeError('Тестовый сервер не запустился за 120 секунд')


def stop_environment(process, smtp_server):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
    if smtp_server:
        smtp_server.shutdown()
        smtp_server.server_close()


# ==============================================================================
# HTTP-КЛИЕНТ
# ==============================================================================
class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, method, path, payload=None):
        data = None
        headers = {'Accept': 'application/json'}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=60) as resp:
                raw = resp.read()
                ctype = resp.headers.get('Content-Type', '')
                if 'application/json' in ctype:
                    return resp.status, json.loads(raw.decode('utf-8')), ctype
                return resp.status, raw, ctype
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                body = json.loads(raw.decode('utf-8'))
            except Exception:
                body = raw
            return exc.code, body, exc.headers.get('Content-Type', '')

    def get(self, path):
        return self.request('GET', path)

    def post(self, path, payload=None):
        return self.request('POST', path, payload or {})

    def put(self, path, payload=None):
        return self.request('PUT', path, payload or {})

    def delete(self, path, payload=None):
        return self.request('DELETE', path, payload or {})


def run_checks():
    stamp = f"{int(time.time())}{random.randint(100, 999)}"
    email = f'accept_{stamp}@bsuir.by'
    password = 'Student123!'
    new_password = 'Student456!'

    print('\n=== 1. Healthcheck и статика ===')
    anon = Client()
    st, body, _ = anon.get('/api/health')
    check('health 200 + db connected', st == 200 and body.get('db') == 'connected', f'{st} {body}')
    st, body, ctype = anon.get('/')
    check('SPA index.html отдаётся', st == 200 and 'text/html' in ctype, f'{st} {ctype}')

    print('\n=== 2. Регистрация: роль ADMIN игнорируется, код только в письме ===')
    student = Client()
    st, body, _ = student.post('/api/auth/register', {
        'email': email, 'password': password, 'full_name': 'Тестовый Студент',
        'role': 'ADMIN', 'group_name': '420604'})
    check('register 201', st == 201, f'{st} {body}')
    check('роль принудительно STUDENT',
          st == 201 and body.get('user', {}).get('role') == 'STUDENT', body)
    check('verification_required=True', body.get('verification_required') is True, body)
    check('OTP НЕ возвращается в JSON',
          'debug_code' not in body and 'debug_hint' not in body, body)

    code = wait_for_code(email)
    check('OTP получен реальным письмом', bool(re.fullmatch(r'\d{6}', code)), code)

    st, body, _ = student.post('/api/auth/login', {'email': email, 'password': password})
    check('вход до подтверждения запрещён (403)',
          st == 403 and body.get('needs_verification') is True, f'{st} {body}')

    st, body, _ = student.post('/api/auth/verify-email', {'email': email, 'code': '000000'})
    check('неверный OTP отклонён (400)', st == 400, f'{st} {body}')

    st, body, _ = student.post('/api/auth/resend-verification', {'email': email})
    if st == 200:
        check('повторная отправка OTP', True, f'{st} {body}')
        code = wait_for_code(email)
    else:
        # Кулдаун 60 секунд — штатная защита от спама письмами
        check('повторная отправка ограничена кулдауном 60 с',
              st == 400 and 'минут' in str(body.get('error', '')), f'{st} {body}')

    st, body, _ = student.post('/api/auth/verify-email', {'email': email, 'code': code})
    check('подтверждение e-mail + сессия', st == 200 and body.get('user', {}).get('is_verified'), f'{st} {body}')

    st, body, _ = student.get('/api/auth/me')
    check('/api/auth/me авторизован как STUDENT',
          st == 200 and body.get('authenticated') and body['user']['role'] == 'STUDENT', body)

    print('\n=== 3. RBAC: запрет админских отчётов и экспорта студенту ===')
    for path in ('/api/reports/excel', '/api/reports/word', '/api/export/csv',
                 '/api/export/json', '/api/export/xml', '/api/orders/all', '/api/users'):
        st, body, _ = student.get(path)
        check(f'STUDENT -> {path} = 403', st == 403, f'{st} {body}')

    st, body, _ = student.get('/api/reports/certificate/1')
    check('сертификат без завершения курса = 403', st == 403, f'{st} {body}')

    print('\n=== 4. Корзина, промокод, checkout, сходимость сумм ===')
    st, body, _ = student.get('/api/courses')
    check('каталог курсов доступен', st == 200 and len(body) >= 9, f'{st} {len(body) if isinstance(body, list) else body}')

    st, body, _ = student.post('/api/cart/add', {'course_id': 1})
    check('добавление в корзину', st == 200 and body.get('success'), body)

    st, cart, _ = student.get('/api/cart?currency=BYN&promo=ITAS20')
    check('корзина: скидка 20% применена', st == 200 and cart.get('discount_percent') == 20, cart)
    check('корзина: баланс бонусов в ответе', 'bonus_balance' in cart, cart)

    st, order, _ = student.post('/api/cart/checkout',
                                {'currency_code': 'BYN', 'promo_code': 'ITAS20'})
    ok = st == 200 and order.get('success')
    check('checkout успешен', ok, f'{st} {order}')
    if ok:
        o = order['order']
        items_sum = round(sum(i['price_byn'] for i in o['items']), 2)
        check('SUM(order_items) == orders.total_amount_byn',
              abs(items_sum - o['total_amount_byn']) < 0.005,
              f"{items_sum} != {o['total_amount_byn']}")
        check('итог со скидкой 20% (120 -> 96)', abs(o['total_amount_byn'] - 96.0) < 0.01, o['total_amount_byn'])
        check('кэшбэк 5% начислен', abs(o['bonus_earned_byn'] - 4.8) < 0.01, o['bonus_earned_byn'])
        check('позиции содержат discount_byn/bonus_byn',
              all('discount_byn' in i and 'bonus_byn' in i for i in o['items']), o['items'])

    st, history, _ = student.get('/api/orders/my')
    check('история заказов с позициями', st == 200 and history and history[0]['items'], history)

    st, body, _ = student.get('/api/student/bonus')
    check('бонусный баланс доступен', st == 200 and body.get('balance', 0) >= 4.8, body)

    print('\n=== 5. Завершение курса, награда и сертификат ===')
    completed = False
    for _ in range(3):
        st, body, _ = student.post('/api/learning/advance', {'course_id': 1})
        completed = st == 200 and body.get('status') == 'completed'
    check('курс завершён за 3 модуля', completed, body)
    check('бонус за завершение курса +10', abs(float(body.get('bonus_awarded', 0)) - 10.0) < 0.01, body)

    st, body, _ = student.post('/api/learning/advance', {'course_id': 1})
    check('повторное завершение отклонено', st == 400, f'{st} {body}')

    st, body, ctype = student.get('/api/reports/certificate/1')
    check('сертификат PDF после завершения', st == 200 and 'application/pdf' in ctype, f'{st} {ctype}')

    st, dash, _ = student.get('/api/student/dashboard')
    check('ЛК: dashboard 200', st == 200, f'{st} {dash}')
    if st == 200:
        check('heatmap: 365 дней', len(dash.get('heatmap', {}).get('days', [])) == 365, len(dash.get('heatmap', {}).get('days', [])))
        check('skills: 3 компетенции', len(dash.get('skills', [])) == 3, dash.get('skills'))
        check('orders в dashboard', len(dash.get('orders', [])) >= 1, dash.get('orders'))

    print('\n=== 6. Сброс пароля и отзыв сессий ===')
    st, body, _ = anon.post('/api/auth/forgot-password', {'email': email})
    check('forgot-password принят', st == 200, f'{st} {body}')
    check('код сброса НЕ возвращается в JSON', 'debug_code' not in body, body)
    reset_code = wait_for_code(email)

    st, body, _ = anon.post('/api/auth/reset-password',
                            {'email': email, 'code': reset_code, 'new_password': new_password})
    check('reset-password успешен', st == 200, f'{st} {body}')

    st, body, _ = student.get('/api/auth/me')
    check('старая сессия отозвана после смены пароля',
          st == 200 and not body.get('authenticated'), body)

    st, body, _ = anon.post('/api/auth/login', {'email': email, 'password': password})
    check('старый пароль больше не работает', st == 400, f'{st} {body}')

    st, body, _ = anon.post('/api/auth/login', {'email': email, 'password': new_password})
    check('вход с новым паролем', st == 200 and body.get('user', {}).get('email') == email, f'{st} {body}')

    print('\n=== 7. Rate-limit (5 попыток за 5 минут) ===')
    rl = Client()
    codes = []
    for _ in range(6):
        st, body, _ = rl.post('/api/auth/login', {'email': f'no_such_{stamp}@bsuir.by', 'password': 'x' * 8})
        codes.append(st)
    check('6-я попытка возвращает 429', codes[-1] == 429, codes)

    print('\n=== 8. Админ: отчёты, экспорт, рассылка, CRUD ===')
    admin = Client()
    st, body, _ = admin.post('/api/auth/login', {'email': 'savostikova@bsuir.by', 'password': 'Admin123!'})
    check('вход администратора', st == 200 and body.get('user', {}).get('role') == 'ADMIN', f'{st} {body}')

    for path, ctype_part in (('/api/reports/excel', 'spreadsheet'),
                             ('/api/reports/word', 'wordprocessingml'),
                             ('/api/export/csv', 'text/csv'),
                             ('/api/export/json', 'application/json'),
                             ('/api/export/xml', 'xml')):
        st, body, ctype = admin.get(path)
        check(f'ADMIN -> {path} 200', st == 200 and ctype_part in ctype, f'{st} {ctype}')

    st, body, _ = admin.get('/api/users?search=a&role=STUDENT&sort_by=full_name')
    check('users: поиск ILIKE + фильтр + сортировка', st == 200 and isinstance(body, list), f'{st} {body}')

    st, body, _ = admin.post('/api/admin/broadcast',
                             {'subject': 'Приёмочный тест', 'message': 'Проверка рассылки'})
    check('системная рассылка доставлена', st == 200 and body.get('total', 0) >= 1
          and body.get('sent', 0) == body.get('total', 0), f'{st} {body}')

    st, body, _ = admin.get('/api/analytics/matrix')
    check('матрица компетенций с оконными функциями', st == 200 and body and 'level_rank' in body[0], f'{st} {body[:1]}')
    st, body, _ = admin.get('/api/analytics/popularity')
    check('популярность с RANK()', st == 200 and body and 'popularity_rank' in body[0], f'{st} {body[:1]}')

    print('\n=== 9. Идемпотентность импорта вопросов ===')
    st, test_before, _ = anon.get('/api/tests/entry/1')
    q_before = len(test_before['questions'])
    o_before = sum(len(q['options']) for q in test_before['questions'])

    import_payload = {
        'format': 'json',
        'content': json.dumps([{
            'question_text': f'ACCEPTANCE-{stamp}: проверка идемпотентности?',
            'difficulty': 1, 'points': 5,
            'options': [
                {'option_text': 'Да', 'is_correct': True},
                {'option_text': 'Нет', 'is_correct': False},
            ]
        }], ensure_ascii=False)
    }
    admin.post('/api/import/questions/1', import_payload)
    admin.post('/api/import/questions/1', import_payload)
    st, test_after, _ = anon.get('/api/tests/entry/1')
    q_after = len(test_after['questions'])
    o_after = sum(len(q['options']) for q in test_after['questions'])
    check('повторный импорт не создал дубль вопроса', q_after == q_before + 1, f'{q_before} -> {q_after}')
    check('повторный импорт не создал дубли вариантов', o_after == o_before + 2, f'{o_before} -> {o_after}')

    print('\n=== 10. Заявки менторов, мягкое удаление и логи писем ===')
    mentor = Client()
    st, body, _ = mentor.post('/api/auth/login',
                              {'email': 'lappo@bsuir.by', 'password': 'Mentor123!'})
    check('вход ментора', st == 200 and body.get('user', {}).get('role') == 'MENTOR', f'{st} {body}')

    temp_title = f'ACCEPTANCE-{stamp} курс ментора'
    st, body, _ = mentor.post('/api/courses', {
        'title': temp_title,
        'description': 'Временный курс для приёмочного теста',
        'competency_id': 1,
        'level_id': 1,
        'price_byn': 50,
        'modules': [{'title': 'Модуль 1', 'description': 'Тест'}],
    })
    check('ментор создаёт собственный курс', st == 200 and body.get('course_id'), f'{st} {body}')
    temp_course_id = body.get('course_id')

    st, body, _ = mentor.put(f'/api/courses/{temp_course_id}',
                             {'title': 'ВЗЛОМ', 'price_byn': 1, 'status': 'active'})
    check('ментор не может напрямую редактировать курс (403)', st == 403, f'{st} {body}')

    st, body, _ = mentor.delete(f'/api/courses/{temp_course_id}')
    check('ментор не может напрямую удалить курс (403)', st == 403, f'{st} {body}')

    new_title = temp_title + ' (обновлён)'
    st, body, _ = mentor.post('/api/mentor/course-requests', {
        'course_id': temp_course_id,
        'request_type': 'EDIT',
        'reason': 'Уточнение названия и цены курса',
        'proposed_data': {'title': new_title, 'price_byn': 75},
    })
    check('создана заявка на редактирование', st == 200 and body.get('request', {}).get('request_id'),
          f'{st} {body}')
    edit_request_id = body.get('request', {}).get('request_id')

    st, body, _ = mentor.post('/api/mentor/course-requests', {
        'course_id': temp_course_id,
        'request_type': 'EDIT',
        'reason': 'Дубликат заявки',
        'proposed_data': {'title': 'Дубликат'},
    })
    check('повторная ожидающая заявка отклонена', st == 400, f'{st} {body}')

    st, body, _ = mentor.get('/api/mentor/course-requests')
    check('ментор видит свои заявки', st == 200 and any(
        r['request_id'] == edit_request_id for r in body), f'{st} {body}')

    st, body, _ = admin.get('/api/admin/course-requests?status=PENDING')
    check('админ видит ожидающие заявки', st == 200 and any(
        r['request_id'] == edit_request_id for r in body), f'{st} {body}')

    st, body, _ = admin.post(f'/api/admin/course-requests/{edit_request_id}/approve',
                             {'comment': 'Согласовано'})
    check('админ одобрил редактирование', st == 200 and body.get('request', {}).get('status') == 'APPROVED',
          f'{st} {body}')

    st, body, _ = anon.get(f'/api/courses/{temp_course_id}')
    check('правка применена к курсу', st == 200 and body.get('title') == new_title,
          f'{st} {body}')
    check('новая цена применена', st == 200 and abs(float(body.get('price_byn', 0)) - 75) < 0.01,
          f'{st} {body.get("price_byn") if st == 200 else body}')

    st, body, _ = mentor.post('/api/mentor/course-requests', {
        'course_id': temp_course_id,
        'request_type': 'DELETE',
        'reason': 'Курс больше не используется в демонстрации',
    })
    check('создана заявка на удаление', st == 200 and body.get('request', {}).get('request_id'),
          f'{st} {body}')
    delete_request_id = body.get('request', {}).get('request_id')

    st, body, _ = admin.post(f'/api/admin/course-requests/{delete_request_id}/approve',
                             {'comment': 'Удалено по регламенту'})
    check('админ одобрил удаление', st == 200 and body.get('request', {}).get('status') == 'APPROVED',
          f'{st} {body}')

    st, body, _ = anon.get(f'/api/courses/{temp_course_id}')
    check('удалённый курс скрыт из каталога (404)', st == 404, f'{st} {body}')

    st, body, _ = mentor.get('/api/mentor/courses')
    check('удалённый курс исчез из кабинета ментора',
          st == 200 and all(c['course_id'] != temp_course_id for c in body), f'{st} {body}')

    # Прямое редактирование и мягкое удаление администратором
    admin_title = f'ACCEPTANCE-{stamp} курс для админа'
    st, body, _ = mentor.post('/api/courses', {
        'title': admin_title, 'description': 'Проверка прямых прав администратора',
        'competency_id': 1, 'level_id': 1, 'price_byn': 60,
        'modules': [{'title': 'Модуль 1', 'description': 'Тест'}],
    })
    admin_course_id = body.get('course_id')
    check('курс для проверки админа создан', st == 200 and admin_course_id, f'{st} {body}')

    st, body, _ = admin.put(f'/api/courses/{admin_course_id}',
                            {'title': admin_title + ' (админ)', 'price_byn': 80, 'status': 'active'})
    check('админ напрямую редактирует курс', st == 200 and body.get('success'), f'{st} {body}')

    st, body, _ = mentor.post('/api/mentor/course-requests', {
        'course_id': admin_course_id,
        'request_type': 'EDIT',
        'reason': 'Заявка перед прямым удалением администратором',
        'proposed_data': {'price_byn': 90},
    })
    pending_before_delete = body.get('request', {}).get('request_id')
    check('создана заявка перед прямым удалением', st == 200 and pending_before_delete, f'{st} {body}')

    st, body, _ = admin.delete(f'/api/courses/{admin_course_id}')
    check('админ мягко удаляет курс', st == 200 and body.get('soft_deleted') is True, f'{st} {body}')

    st, requests, _ = admin.get('/api/admin/course-requests?status=REJECTED')
    check('ожидающая заявка авто-отклонена при удалении курса',
          st == 200 and any(r['request_id'] == pending_before_delete for r in requests),
          f'{st} {requests[:3]}')

    st, body, _ = anon.get(f'/api/courses/{admin_course_id}')
    check('мягко удалённый курс недоступен (404)', st == 404, f'{st} {body}')

    st, body, _ = admin.get('/api/admin/smtp-status')
    check('SMTP-статус доступен и настроен', st == 200 and body.get('configured') is True, f'{st} {body}')

    st, logs, _ = admin.get('/api/admin/email-logs?limit=20')
    check('логи писем доступны администратору', st == 200 and isinstance(logs, list), f'{st} {logs}')
    check('OTP-письмо записано как SENT', any(
        l['recipient'] == email and l['status'] == 'SENT'
        for l in logs), f'{logs[:3]}')

    test_subject = f'ACCEPTANCE SMTP {stamp}'
    st, body, _ = admin.post('/api/admin/test-email',
                             {'recipient': 'savostikova@bsuir.by', 'subject': test_subject})
    check('тестовое письмо реально доставлено', st == 200 and body.get('delivered') is True,
          f'{st} {body}')

    st, logs, _ = admin.get('/api/admin/email-logs?limit=50')
    check('тестовое письмо записано как SENT', st == 200 and any(
        l['subject'] == test_subject and l['status'] == 'SENT'
        for l in logs), f'{st} {logs[:3]}')

    print('\n' + '=' * 60)
    print(f'ИТОГО: успешно {len(PASSED)}, провалено {len(FAILED)}')
    if FAILED:
        print('\nПроваленные проверки:')
        for item in FAILED:
            print('  - ' + item)
        return 1
    print('ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ')
    return 0


def main():
    try:
        process, smtp_server = start_environment()
    except Exception as exc:
        print('Не удалось поднять тестовое окружение:', exc)
        return 2
    try:
        return run_checks()
    finally:
        stop_environment(process, smtp_server)


if __name__ == '__main__':
    sys.exit(main())

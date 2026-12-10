"""
Заявки менторов на редактирование и удаление курсов.

Ментор не может напрямую менять или удалять курс: он создаёт заявку
(PENDING). Администратор одобряет её (изменения применяются в одной
транзакции) или отклоняет с комментарием. Удаление курса — мягкое
(is_deleted = TRUE), поэтому заказы, платежи и сертификаты сохраняются.
"""

import json

import psycopg2

from db.db_manager import execute_query, get_connection, release_connection

REQUEST_TYPES = ('EDIT', 'DELETE')
REQUEST_STATUSES = ('PENDING', 'APPROVED', 'REJECTED')
EDITABLE_FIELDS = ('title', 'description', 'price_byn', 'status', 'competency_id', 'level_id')
ALLOWED_STATUSES = ('draft', 'active', 'archived')


def _validate_edit_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError('Поля для редактирования переданы в неверном формате.')
    filtered = {}
    for key in EDITABLE_FIELDS:
        value = payload.get(key)
        if value is not None and str(value).strip() != '':
            filtered[key] = value
    if 'modules' in payload:
        modules = payload.get('modules')
        if not isinstance(modules, list) or not modules:
            raise ValueError('Список модулей должен быть непустым массивом.')
        filtered['modules'] = modules

    if not filtered:
        raise ValueError('Укажите хотя бы одно новое значение для редактирования.')
    if 'title' in filtered and len(str(filtered['title']).strip()) < 3:
        raise ValueError('Название курса должно содержать не менее 3 символов.')
    if 'price_byn' in filtered:
        try:
            if float(filtered['price_byn']) < 0:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError('Некорректная стоимость курса.')
    if 'status' in filtered and str(filtered['status']) not in ALLOWED_STATUSES:
        raise ValueError('Недопустимый статус курса.')
    return filtered


def create_request(course_id, mentor_id, request_type, proposed_data=None, reason=None):
    """Создать заявку ментора. Возвращает словарь заявки."""
    request_type = str(request_type or '').upper()
    if request_type not in REQUEST_TYPES:
        raise ValueError('Тип заявки должен быть EDIT или DELETE.')
    reason = (reason or '').strip()
    if len(reason) < 5:
        raise ValueError('Укажите причину заявки (не менее 5 символов).')

    course = execute_query(
        'SELECT course_id, title, mentor_id, is_deleted FROM courses WHERE course_id = %s;',
        (course_id,), fetch_one=True
    )
    if not course:
        raise ValueError('Курс не найден.')
    if course['is_deleted']:
        raise ValueError('Курс уже удалён.')
    if int(course['mentor_id']) != int(mentor_id):
        raise ValueError('Можно запрашивать изменения только по своим курсам.')

    payload = None
    if request_type == 'EDIT':
        payload = _validate_edit_payload(proposed_data or {})

    try:
        row = execute_query(
            """
            INSERT INTO course_requests (course_id, mentor_id, request_type,
                                         proposed_data, reason, status)
            VALUES (%s, %s, %s, %s::jsonb, %s, 'PENDING')
            RETURNING request_id, course_id, mentor_id, request_type, proposed_data,
                      reason, status, created_at;
            """,
            (course_id, mentor_id, request_type,
             json.dumps(payload, ensure_ascii=False) if payload is not None else None,
             reason),
            fetch_one=True, commit=True
        )
    except psycopg2.errors.UniqueViolation:
        raise ValueError('По этому курсу уже есть ожидающая заявка такого типа.')

    row['created_at'] = str(row['created_at'])
    row['course_title'] = course['title']
    return row


def list_mentor_requests(mentor_id, limit=100):
    rows = execute_query(
        """
        SELECT r.request_id, r.course_id, c.title AS course_title,
               r.request_type, r.proposed_data, r.reason, r.status,
               r.admin_comment, r.created_at, r.resolved_at
        FROM course_requests r
        JOIN courses c ON r.course_id = c.course_id
        WHERE r.mentor_id = %s
        ORDER BY r.created_at DESC, r.request_id DESC
        LIMIT %s;
        """,
        (mentor_id, int(limit)), fetch_all=True
    )
    for row in rows:
        row['created_at'] = str(row['created_at'])
        if row.get('resolved_at') is not None:
            row['resolved_at'] = str(row['resolved_at'])
    return rows


def list_requests(status='PENDING', limit=200):
    status = str(status or '').upper()
    params = []
    where = ''
    if status in REQUEST_STATUSES:
        where = 'WHERE r.status = %s'
        params.append(status)

    rows = execute_query(
        f"""
        SELECT r.request_id, r.course_id, c.title AS course_title,
               r.mentor_id, u.full_name AS mentor_name, u.email AS mentor_email,
               r.request_type, r.proposed_data, r.reason, r.status,
               r.admin_comment, r.created_at, r.resolved_at,
               c.is_deleted AS course_is_deleted
        FROM course_requests r
        JOIN courses c ON r.course_id = c.course_id
        JOIN users u ON r.mentor_id = u.user_id
        {where}
        ORDER BY CASE WHEN r.status = 'PENDING' THEN 0 ELSE 1 END,
                 r.created_at DESC, r.request_id DESC
        LIMIT %s;
        """,
        tuple(params + [int(limit)]), fetch_all=True
    )
    for row in rows:
        row['created_at'] = str(row['created_at'])
        if row.get('resolved_at') is not None:
            row['resolved_at'] = str(row['resolved_at'])
    return rows


def _apply_edit(cur, course_id, payload):
    sets, params = [], []
    if 'title' in payload:
        title = str(payload['title']).strip()
        if len(title) < 3:
            raise ValueError('Название курса должно содержать не менее 3 символов.')
        sets.append('title = %s')
        params.append(title)
    if 'description' in payload:
        sets.append('description = %s')
        params.append(str(payload['description']))
    if 'price_byn' in payload:
        sets.append('price_byn = %s')
        params.append(float(payload['price_byn']))
    if 'status' in payload:
        status = str(payload['status'])
        if status not in ALLOWED_STATUSES:
            raise ValueError('Недопустимый статус курса.')
        sets.append('status = %s')
        params.append(status)
    if 'competency_id' in payload:
        cur.execute('SELECT competency_id FROM competencies WHERE competency_id = %s;',
                    (int(payload['competency_id']),))
        if not cur.fetchone():
            raise ValueError('Указанная компетенция не найдена.')
        sets.append('competency_id = %s')
        params.append(int(payload['competency_id']))
    if 'level_id' in payload:
        cur.execute('SELECT level_id FROM levels WHERE level_id = %s;',
                    (int(payload['level_id']),))
        if not cur.fetchone():
            raise ValueError('Указанный уровень не найден.')
        sets.append('level_id = %s')
        params.append(int(payload['level_id']))
    if 'modules' in payload:
        sets.append('modules_count = %s')
        params.append(len(payload['modules']))

    if not sets:
        raise ValueError('В заявке нет полей для применения.')

    params.append(course_id)
    cur.execute(f"UPDATE courses SET {', '.join(sets)} WHERE course_id = %s;", tuple(params))

    if 'modules' in payload:
        cur.execute('DELETE FROM course_modules WHERE course_id = %s;', (course_id,))
        for idx, mod in enumerate(payload['modules'], start=1):
            cur.execute(
                'INSERT INTO course_modules (course_id, order_num, title, description) '
                'VALUES (%s, %s, %s, %s);',
                (course_id, idx, mod.get('title', f'Модуль {idx}'),
                 mod.get('description', ''))
            )


def approve_request(request_id, admin_id, comment=None):
    """Одобрить заявку и атомарно применить изменения к курсу."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                'SELECT request_id, course_id, mentor_id, request_type, proposed_data, status '
                'FROM course_requests WHERE request_id = %s FOR UPDATE;',
                (request_id,)
            )
            req = cur.fetchone()
            if not req:
                raise ValueError('Заявка не найдена.')
            req_id, course_id, mentor_id, req_type, payload, status = req
            if status != 'PENDING':
                raise ValueError('Заявка уже обработана.')

            cur.execute('SELECT course_id, is_deleted, title FROM courses '
                        'WHERE course_id = %s FOR UPDATE;', (course_id,))
            course = cur.fetchone()
            if not course:
                raise ValueError('Курс не найден.')

            if req_type == 'DELETE':
                if course[1]:
                    raise ValueError('Курс уже удалён.')
                cur.execute(
                    "UPDATE courses SET is_deleted = TRUE, status = 'archived', "
                    "deleted_at = NOW() WHERE course_id = %s;",
                    (course_id,)
                )
                cur.execute(
                    "UPDATE course_requests SET status = 'REJECTED', "
                    "admin_comment = COALESCE(NULLIF(admin_comment, ''), %s), "
                    "resolved_by = %s, resolved_at = NOW() "
                    "WHERE course_id = %s AND request_id <> %s AND status = 'PENDING';",
                    ('Курс удалён по другой одобренной заявке', admin_id, course_id, req_id)
                )
            else:
                if course[1]:
                    raise ValueError('Курс удалён, редактирование невозможно.')
                _apply_edit(cur, course_id, payload or {})

            cur.execute(
                "UPDATE course_requests SET status = 'APPROVED', admin_comment = %s, "
                "resolved_by = %s, resolved_at = NOW() WHERE request_id = %s;",
                (comment or None, admin_id, request_id)
            )
            cur.execute(
                "INSERT INTO audit_logs (user_id, action, details) "
                "VALUES (%s, %s, %s::jsonb);",
                (admin_id, 'COURSE_REQUEST_APPROVED', json.dumps({
                    'request_id': int(req_id),
                    'course_id': int(course_id),
                    'mentor_id': int(mentor_id),
                    'request_type': req_type,
                }, ensure_ascii=False))
            )
        conn.commit()
        return {'request_id': int(req_id), 'course_id': int(course_id),
                'request_type': req_type, 'status': 'APPROVED'}
    except Exception:
        conn.rollback()
        raise
    finally:
        release_connection(conn)


def reject_request(request_id, admin_id, comment):
    """Отклонить заявку с обязательным комментарием."""
    comment = (comment or '').strip()
    if len(comment) < 3:
        raise ValueError('Укажите комментарий к отклонению (не менее 3 символов).')

    row = execute_query(
        "UPDATE course_requests SET status = 'REJECTED', admin_comment = %s, "
        "resolved_by = %s, resolved_at = NOW() "
        "WHERE request_id = %s AND status = 'PENDING' "
        "RETURNING request_id, course_id, mentor_id, request_type;",
        (comment, admin_id, request_id), fetch_one=True, commit=True
    )
    if not row:
        raise ValueError('Заявка не найдена или уже обработана.')

    execute_query(
        "INSERT INTO audit_logs (user_id, action, details) VALUES (%s, 'COURSE_REQUEST_REJECTED', %s::jsonb);",
        (admin_id, json.dumps({'request_id': int(row['request_id']),
                               'course_id': int(row['course_id'])}, ensure_ascii=False)),
        commit=True
    )
    row['status'] = 'REJECTED'
    return row

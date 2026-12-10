"""
Сервис курсов и модулей на чистом SQL.

Поддерживает:
  * публичный каталог (только активные и неудалённые курсы);
  * кабинет ментора (только собственные курсы, включая черновики);
  * админ-панель (все неудалённые курсы, поиск и фильтрация);
  * мягкое удаление (is_deleted) — история заказов и сертификаты не ломаются.
"""

from decimal import Decimal, InvalidOperation

from db.db_manager import execute_query, get_connection, release_connection

ALLOWED_STATUSES = ('draft', 'active', 'archived')

_COURSE_FIELDS = """
    c.course_id, c.title, c.description, c.price_byn, c.modules_count, c.status,
    c.is_deleted, c.deleted_at, c.created_at,
    comp.competency_id, comp.name AS competency_name,
    lvl.level_id, lvl.name AS level_name,
    u.full_name AS mentor_name, m.position AS mentor_position
"""


def _money(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError('Некорректная стоимость курса.')
    if amount < 0:
        raise ValueError('Стоимость курса не может быть отрицательной.')
    return amount


def _validate_status(status):
    if status not in ALLOWED_STATUSES:
        raise ValueError('Недопустимый статус курса.')
    return status


def get_courses(competency_id=None, level_id=None, search=None, sort_by='course_id',
                status='active', mentor_id=None, include_deleted=False):
    """Список курсов с фильтрами. По умолчанию — только активные неудалённые."""
    conditions = []
    params = []

    if not include_deleted:
        conditions.append('c.is_deleted = FALSE')
    if status:
        conditions.append('c.status = %s')
        params.append(_validate_status(status))
    if mentor_id:
        conditions.append('c.mentor_id = %s')
        params.append(int(mentor_id))
    if competency_id:
        conditions.append('c.competency_id = %s')
        params.append(int(competency_id))
    if level_id:
        conditions.append('c.level_id = %s')
        params.append(int(level_id))
    if search:
        conditions.append('(c.title ILIKE %s OR c.description ILIKE %s)')
        params.extend([f'%{search}%', f'%{search}%'])

    where_clause = ('WHERE ' + ' AND '.join(conditions)) if conditions else ''
    allowed_sorts = {
        'course_id': 'c.course_id ASC',
        'title': 'c.title ASC',
        'price_asc': 'c.price_byn ASC',
        'price_desc': 'c.price_byn DESC',
        'created_at': 'c.created_at DESC',
    }
    order_clause = 'ORDER BY ' + allowed_sorts.get(sort_by, 'c.course_id ASC')

    sql = f"""
        SELECT {_COURSE_FIELDS}
        FROM courses c
        JOIN competencies comp ON c.competency_id = comp.competency_id
        JOIN levels lvl ON c.level_id = lvl.level_id
        JOIN mentors m ON c.mentor_id = m.user_id
        JOIN users u ON m.user_id = u.user_id
        {where_clause}
        {order_clause};
    """
    rows = execute_query(sql, tuple(params), fetch_all=True)
    for row in rows:
        row['price_byn'] = float(row['price_byn'])
        row['created_at'] = str(row['created_at'])
        if row.get('deleted_at') is not None:
            row['deleted_at'] = str(row['deleted_at'])
    return rows


def get_admin_courses(search=None, status=None, limit=500):
    rows = get_courses(search=search, status=status or None, sort_by='created_at')
    return rows[:int(limit)]


def get_course_by_id(course_id, include_deleted=False):
    condition = '' if include_deleted else 'AND c.is_deleted = FALSE'
    sql = f"""
        SELECT {_COURSE_FIELDS}
        FROM courses c
        JOIN competencies comp ON c.competency_id = comp.competency_id
        JOIN levels lvl ON c.level_id = lvl.level_id
        JOIN mentors m ON c.mentor_id = m.user_id
        JOIN users u ON m.user_id = u.user_id
        WHERE c.course_id = %s {condition};
    """
    course = execute_query(sql, (course_id,), fetch_one=True)
    if not course:
        return None

    course['price_byn'] = float(course['price_byn'])
    course['created_at'] = str(course['created_at'])
    if course.get('deleted_at') is not None:
        course['deleted_at'] = str(course['deleted_at'])

    modules = execute_query(
        'SELECT module_id, order_num, title, description FROM course_modules '
        'WHERE course_id = %s ORDER BY order_num;',
        (course_id,), fetch_all=True
    )
    course['modules'] = modules
    return course


def create_course(title, description, competency_id, level_id, mentor_id, price_byn, modules):
    title = (title or '').strip()
    if len(title) < 3:
        raise ValueError('Название курса должно содержать не менее 3 символов.')
    price_byn = _money(price_byn)
    modules = modules or []
    modules_count = len(modules) if modules else 1

    competency = execute_query('SELECT competency_id FROM competencies WHERE competency_id = %s;',
                               (competency_id,), fetch_one=True)
    if not competency:
        raise ValueError('Указанная компетенция не найдена.')
    level = execute_query('SELECT level_id FROM levels WHERE level_id = %s;',
                          (level_id,), fetch_one=True)
    if not level:
        raise ValueError('Указанный уровень не найден.')

    sql = """
        INSERT INTO courses (title, description, competency_id, level_id, mentor_id,
                             price_byn, modules_count, status, is_deleted)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 'active', FALSE)
        RETURNING course_id;
    """
    res = execute_query(sql, (title, description or '', competency_id, level_id,
                              mentor_id, price_byn, modules_count),
                        fetch_one=True, commit=True)
    course_id = res['course_id']

    for idx, mod in enumerate(modules, start=1):
        execute_query(
            'INSERT INTO course_modules (course_id, order_num, title, description) '
            'VALUES (%s, %s, %s, %s);',
            (course_id, idx, mod.get('title', f'Модуль {idx}'),
             mod.get('description', '')), commit=True
        )
    return course_id


def update_course(course_id, title=None, description=None, price_byn=None,
                  status=None, competency_id=None, level_id=None, modules=None):
    """Прямое редактирование курса (только администратор)."""
    course = execute_query('SELECT course_id, is_deleted FROM courses WHERE course_id = %s;',
                           (course_id,), fetch_one=True)
    if not course:
        raise ValueError('Курс не найден.')
    if course['is_deleted']:
        raise ValueError('Курс удалён и недоступен для редактирования.')

    sets, params = [], []
    if title is not None:
        title = str(title).strip()
        if len(title) < 3:
            raise ValueError('Название курса должно содержать не менее 3 символов.')
        sets.append('title = %s')
        params.append(title)
    if description is not None:
        sets.append('description = %s')
        params.append(str(description))
    if price_byn is not None:
        sets.append('price_byn = %s')
        params.append(_money(price_byn))
    if status is not None:
        sets.append('status = %s')
        params.append(_validate_status(status))
    if competency_id is not None:
        if not execute_query('SELECT competency_id FROM competencies WHERE competency_id = %s;',
                             (competency_id,), fetch_one=True):
            raise ValueError('Указанная компетенция не найдена.')
        sets.append('competency_id = %s')
        params.append(int(competency_id))
    if level_id is not None:
        if not execute_query('SELECT level_id FROM levels WHERE level_id = %s;',
                             (level_id,), fetch_one=True):
            raise ValueError('Указанный уровень не найден.')
        sets.append('level_id = %s')
        params.append(int(level_id))
    if modules is not None:
        if not isinstance(modules, list) or not modules:
            raise ValueError('Список модулей не может быть пустым.')
        sets.append('modules_count = %s')
        params.append(len(modules))

    if not sets:
        raise ValueError('Нет полей для обновления.')

    params.append(course_id)
    execute_query(f'UPDATE courses SET {", ".join(sets)} WHERE course_id = %s;',
                  tuple(params), commit=True)

    if modules is not None:
        execute_query('DELETE FROM course_modules WHERE course_id = %s;',
                      (course_id,), commit=True)
        for idx, mod in enumerate(modules, start=1):
            execute_query(
                'INSERT INTO course_modules (course_id, order_num, title, description) '
                'VALUES (%s, %s, %s, %s);',
                (course_id, idx, mod.get('title', f'Модуль {idx}'),
                 mod.get('description', '')), commit=True
            )

    return get_course_by_id(course_id, include_deleted=True)


def soft_delete_course(course_id):
    """Мягкое удаление: курс скрывается, история заказов остаётся целой."""
    course = execute_query('SELECT course_id, is_deleted FROM courses WHERE course_id = %s;',
                           (course_id,), fetch_one=True)
    if not course:
        raise ValueError('Курс не найден.')
    if course['is_deleted']:
        raise ValueError('Курс уже удалён.')
    return execute_query(
        "UPDATE courses SET is_deleted = TRUE, status = 'archived', deleted_at = NOW() "
        "WHERE course_id = %s RETURNING course_id, is_deleted, status, deleted_at;",
        (course_id,), fetch_one=True, commit=True
    )


# Совместимость со старым именем: удаление курса теперь всегда мягкое.
def delete_course(course_id):
    return soft_delete_course(course_id)

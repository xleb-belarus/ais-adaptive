"""
Сервис мониторинга учебного процесса и освоения модулей на чистом SQL.
Расчёт доли пройденных модулей по формуле (2.4) и награда за завершение курса.
"""

from decimal import Decimal

from db.db_manager import execute_query
from services import bonus_service
from services.auth_service import log_activity


def get_student_enrollments(student_id):
    """
    Назначенные курсы студента с расчётом прогресса (2.4):
    D = (completed_modules / modules_count) * 100%
    """
    sql = """
        SELECT se.enrollment_id, se.student_id, se.course_id, se.status,
               se.completed_modules, c.modules_count,
               se.enrolled_at, se.last_activity,
               c.title AS course_title, c.description AS course_description,
               comp.name AS competency_name, lvl.name AS level_name,
               u.full_name AS mentor_name,
               ROUND((se.completed_modules::numeric * 100.0 / NULLIF(c.modules_count, 0)), 1) AS progress_percent
        FROM student_enrollments se
        JOIN courses c ON se.course_id = c.course_id
        JOIN competencies comp ON c.competency_id = comp.competency_id
        JOIN levels lvl ON c.level_id = lvl.level_id
        JOIN mentors m ON c.mentor_id = m.user_id
        JOIN users u ON m.user_id = u.user_id
        WHERE se.student_id = %s
        ORDER BY se.last_activity DESC;
    """
    rows = execute_query(sql, (student_id,), fetch_all=True)
    for r in rows:
        r['progress_percent'] = float(r['progress_percent']) if r['progress_percent'] is not None else 0.0
    return rows


def advance_course_progress(student_id, course_id):
    """
    Изучение очередного модуля. Увеличивает completed_modules на 1.
    При достижении 100% переводит статус в 'completed' и однократно
    начисляет бонус за завершение курса.
    """
    course = execute_query("SELECT title, modules_count FROM courses WHERE course_id = %s;",
                           (course_id,), fetch_one=True)
    if not course:
        raise ValueError('Курс не найден.')
    modules_count = course['modules_count']

    enroll = execute_query(
        "SELECT enrollment_id, completed_modules, status FROM student_enrollments "
        "WHERE student_id = %s AND course_id = %s;",
        (student_id, course_id), fetch_one=True
    )
    if not enroll:
        raise ValueError('Студент не зачислен на данный курс.')
    if enroll['status'] == 'completed' and enroll['completed_modules'] >= modules_count:
        raise ValueError('Курс уже полностью завершён.')

    current_completed = enroll['completed_modules']
    was_completed = enroll['status'] == 'completed'
    new_completed = min(current_completed + 1, modules_count)
    new_status = 'completed' if new_completed >= modules_count else 'in_progress'

    res = execute_query("""
        UPDATE student_enrollments
        SET completed_modules = %s, status = %s, last_activity = NOW()
        WHERE student_id = %s AND course_id = %s
        RETURNING enrollment_id, completed_modules, status;
    """, (new_completed, new_status, student_id, course_id), fetch_one=True, commit=True)

    execute_query(
        "INSERT INTO audit_logs (user_id, action, details) VALUES (%s, 'MODULE_COMPLETED', %s::jsonb);",
        (student_id, '{"course_id": %s, "completed_modules": %s, "status": "%s"}'
         % (int(course_id), int(new_completed), new_status)),
        commit=True
    )
    log_activity(student_id, 'MODULE_COMPLETED', course_id, 2)

    bonus_awarded = Decimal('0.00')
    if new_status == 'completed' and not was_completed:
        bonus_awarded = bonus_service.award_course_completion(student_id, course_id)
        if bonus_awarded > 0:
            execute_query(
                "INSERT INTO audit_logs (user_id, action, details) "
                "VALUES (%s, 'COURSE_COMPLETION_BONUS', %s::jsonb);",
                (student_id, '{"course_id": %s, "amount": "%s"}'
                 % (int(course_id), bonus_awarded)),
                commit=True
            )

    res['modules_count'] = modules_count
    res['progress_percent'] = round(new_completed * 100.0 / modules_count, 1) if modules_count else 100.0
    res['bonus_awarded'] = float(bonus_awarded)
    res['course_title'] = course['title']
    return res

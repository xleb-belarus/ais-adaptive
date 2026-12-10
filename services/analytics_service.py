"""
Сервис бизнес-аналитики и расчёт метрик на чистом SQL.

Исправлены кратные JOIN-размножения строк (подзапросы + COUNT(DISTINCT)),
добавлены реальные оконные функции PostgreSQL: OVER (PARTITION BY ...),
RANK(), DENSE_RANK(), PERCENT_RANK(), накопительные SUM() OVER (ORDER BY ...).
"""

from datetime import date, datetime, timedelta

from db.db_manager import execute_query


def _as_int(value):
    return int(value or 0)


def _as_float(value):
    return float(value or 0)


def get_kpi_metrics():
    """Сводные ключевые показатели эффективности (KPI) дашборда."""
    row = execute_query("""
        SELECT
            (SELECT COUNT(*) FROM students) AS students_count,
            (SELECT COUNT(*) FROM courses WHERE status = 'active' AND is_deleted = FALSE) AS courses_count,
            (SELECT COUNT(*) FROM student_enrollments) AS enrollments_count,
            (SELECT COUNT(*) FROM student_enrollments WHERE status = 'completed') AS completed_count,
            (SELECT COUNT(*) FROM orders WHERE status = 'paid') AS orders_count,
            (SELECT COALESCE(SUM(total_amount_byn), 0) FROM orders WHERE status = 'paid') AS total_revenue_byn,
            (SELECT ROUND(COALESCE(AVG(percentage), 0), 1) FROM test_results) AS avg_score_percent,
            (SELECT COALESCE(SUM(amount), 0) FROM bonus_transactions WHERE amount > 0) AS bonus_issued,
            (SELECT COALESCE(-SUM(amount), 0) FROM bonus_transactions WHERE amount < 0) AS bonus_spent,
            (SELECT COUNT(*) FROM users WHERE is_verified = TRUE) AS verified_users;
    """, fetch_one=True)

    enrollments = _as_int(row['enrollments_count'])
    completed = _as_int(row['completed_count'])

    return {
        'students_count': _as_int(row['students_count']),
        'courses_count': _as_int(row['courses_count']),
        'enrollments_count': enrollments,
        'completed_count': completed,
        'orders_count': _as_int(row['orders_count']),
        'total_revenue_byn': _as_float(row['total_revenue_byn']),
        'avg_score_percent': _as_float(row['avg_score_percent']),
        'conversion_rate': round(completed * 100.0 / enrollments, 1) if enrollments else 0.0,
        'bonus_issued_byn': _as_float(row['bonus_issued']),
        'bonus_spent_byn': _as_float(row['bonus_spent']),
        'verified_users': _as_int(row['verified_users']),
    }


def get_competency_level_analytics():
    """
    Матрица «компетенция × уровень» без размножения строк.

    Попытки тестов и зачисления агрегируются в отдельных CTE, затем
    соединяются с справочниками. Оконные функции дают ранг уровня внутри
    компетенции и долю уровня в общем числе студентов компетенции.
    """
    sql = """
        WITH attempts AS (
            SELECT c.competency_id,
                   tr.level_id,
                   COUNT(*) AS attempts_count,
                   AVG(tr.percentage) AS avg_percent
            FROM test_results tr
            JOIN tests t ON tr.test_id = t.test_id
            JOIN competencies c ON t.competency_id = c.competency_id
            WHERE tr.level_id IS NOT NULL
            GROUP BY c.competency_id, tr.level_id
        ),
        enroll AS (
            SELECT c.competency_id,
                   c.level_id,
                   COUNT(DISTINCT se.student_id) AS students_count,
                   COUNT(DISTINCT se.enrollment_id) FILTER (WHERE se.status = 'completed') AS completed_count
            FROM courses c
            JOIN student_enrollments se ON se.course_id = c.course_id
            GROUP BY c.competency_id, c.level_id
        )
        SELECT
            c.competency_id,
            c.name AS competency_name,
            l.level_id,
            l.name AS level_name,
            l.rank_no,
            COALESCE(a.attempts_count, 0) AS total_attempts,
            ROUND(COALESCE(a.avg_percent, 0), 2) AS avg_score_percent,
            COALESCE(e.students_count, 0) AS enrolled_students,
            COALESCE(e.completed_count, 0) AS completed_count,
            RANK() OVER (
                PARTITION BY c.competency_id
                ORDER BY COALESCE(a.avg_percent, 0) DESC, l.rank_no
            ) AS level_rank,
            SUM(COALESCE(e.students_count, 0)) OVER (PARTITION BY c.competency_id)
                AS students_in_competency,
            DENSE_RANK() OVER (ORDER BY COALESCE(e.students_count, 0) DESC)
                AS popularity_dense_rank
        FROM competencies c
        CROSS JOIN levels l
        LEFT JOIN attempts a ON a.competency_id = c.competency_id AND a.level_id = l.level_id
        LEFT JOIN enroll e ON e.competency_id = c.competency_id AND e.level_id = l.level_id
        ORDER BY c.competency_id, l.rank_no;
    """
    rows = execute_query(sql, fetch_all=True)
    for r in rows:
        r['avg_score_percent'] = _as_float(r['avg_score_percent'])
        r['total_attempts'] = _as_int(r['total_attempts'])
        r['enrolled_students'] = _as_int(r['enrolled_students'])
        r['completed_count'] = _as_int(r['completed_count'])
        r['students_in_competency'] = _as_int(r['students_in_competency'])
    return rows


def get_course_popularity():
    """
    Популярность курсов: число различных студентов и выручка.
    Ранжирование через RANK() OVER (ORDER BY ...) без декартова произведения.
    """
    sql = """
        WITH enr AS (
            SELECT course_id, COUNT(DISTINCT student_id) AS total_students
            FROM student_enrollments
            GROUP BY course_id
        ),
        rev AS (
            SELECT course_id, SUM(price_byn) AS revenue_byn
            FROM order_items
            GROUP BY course_id
        ),
        total AS (
            SELECT COUNT(*) AS all_enrollments FROM student_enrollments
        )
        SELECT
            c.course_id,
            c.title,
            comp.name AS comp_name,
            lvl.name AS lvl_name,
            COALESCE(enr.total_students, 0) AS total_students,
            COALESCE(rev.revenue_byn, 0) AS revenue_byn,
            RANK() OVER (ORDER BY COALESCE(enr.total_students, 0) DESC,
                                  COALESCE(rev.revenue_byn, 0) DESC) AS popularity_rank,
            ROUND(100.0 * COALESCE(enr.total_students, 0) / NULLIF((SELECT all_enrollments FROM total), 0), 1)
                AS share_percent
        FROM courses c
        JOIN competencies comp ON c.competency_id = comp.competency_id
        JOIN levels lvl ON c.level_id = lvl.level_id
        LEFT JOIN enr ON enr.course_id = c.course_id
        LEFT JOIN rev ON rev.course_id = c.course_id
        ORDER BY popularity_rank, c.course_id;
    """
    rows = execute_query(sql, fetch_all=True)
    for r in rows:
        r['revenue_byn'] = _as_float(r['revenue_byn'])
        r['total_students'] = _as_int(r['total_students'])
        r['share_percent'] = _as_float(r['share_percent'])
    return rows


def get_recent_audit_logs(limit=25):
    sql = """
        SELECT a.log_id, a.user_id, u.email, u.full_name, a.action, a.details, a.created_at
        FROM audit_logs a
        LEFT JOIN users u ON a.user_id = u.user_id
        ORDER BY a.created_at DESC
        LIMIT %s;
    """
    rows = execute_query(sql, (int(limit),), fetch_all=True)
    for r in rows:
        r['created_at'] = str(r['created_at'])
    return rows


def get_activity_heatmap(student_id, days=365):
    """
    Данные для GitHub-style heatmap: активность по дням за последний год.
    Оконные функции: накопительная сумма баллов и ранг самых активных дней.
    """
    days = max(7, min(int(days or 365), 730))
    sql = """
        WITH span AS (
            SELECT generate_series(
                       (CURRENT_DATE - (%s::int - 1))::date,
                       CURRENT_DATE,
                       INTERVAL '1 day'
                   )::date AS day
        ),
        agg AS (
            SELECT created_at::date AS day,
                   COUNT(*)::int AS actions,
                   SUM(points)::int AS points
            FROM activity_logs
            WHERE user_id = %s
              AND created_at >= (CURRENT_DATE - (%s::int - 1))
            GROUP BY 1
        )
        SELECT s.day,
               COALESCE(a.actions, 0) AS actions,
               COALESCE(a.points, 0) AS points,
               SUM(COALESCE(a.points, 0)) OVER (ORDER BY s.day) AS cumulative_points,
               RANK() OVER (ORDER BY COALESCE(a.points, 0) DESC) AS activity_day_rank
        FROM span s
        LEFT JOIN agg a ON a.day = s.day
        ORDER BY s.day;
    """
    rows = execute_query(sql, (days, student_id, days), fetch_all=True)
    result = []
    for r in rows:
        result.append({
            'day': r['day'].isoformat() if hasattr(r['day'], 'isoformat') else str(r['day']),
            'actions': _as_int(r['actions']),
            'points': _as_int(r['points']),
            'cumulative_points': _as_int(r['cumulative_points']),
            'activity_day_rank': _as_int(r['activity_day_rank']),
        })

    # Серии активности считаем по календарю, а не SQL-ом (удобнее для UI)
    max_streak = current_streak = 0
    prev_day = None
    for item in result:
        day = date.fromisoformat(item['day'])
        if item['actions'] > 0:
            if prev_day is not None and (day - prev_day).days == 1:
                current_streak += 1
            else:
                current_streak = 1
            max_streak = max(max_streak, current_streak)
            prev_day = day
        else:
            current_streak = 0
            prev_day = None

    total_points = result[-1]['cumulative_points'] if result else 0
    active_days = sum(1 for item in result if item['actions'] > 0)
    return {
        'days': result,
        'total_points': total_points,
        'active_days': active_days,
        'max_streak': max_streak,
        'period_days': days,
    }


def get_student_skills(student_id):
    """
    Матрица освоенных компетенций студента: лучший результат теста,
    достигнутый уровень (с учётом «дыр» в порогах) и ранги через оконные функции.
    """
    sql = """
        WITH best AS (
            SELECT t.competency_id,
                   MAX(tr.percentage) AS best_percent,
                   COUNT(*) AS attempts,
                   MAX(tr.taken_at) AS last_attempt_at
            FROM test_results tr
            JOIN tests t ON tr.test_id = t.test_id
            WHERE tr.student_id = %s AND t.competency_id IS NOT NULL
            GROUP BY t.competency_id
        ),
        done AS (
            SELECT c.competency_id,
                   COUNT(DISTINCT se.enrollment_id) AS completed_courses
            FROM student_enrollments se
            JOIN courses c ON se.course_id = c.course_id
            WHERE se.student_id = %s AND se.status = 'completed'
            GROUP BY c.competency_id
        )
        SELECT
            c.competency_id,
            c.code,
            c.name,
            COALESCE(b.best_percent, 0) AS best_percent,
            COALESCE(b.attempts, 0) AS attempts,
            b.last_attempt_at,
            COALESCE(d.completed_courses, 0) AS completed_courses,
            lvl.level_id,
            COALESCE(lvl.name, 'Не определён') AS level_name,
            lvl.rank_no,
            RANK() OVER (ORDER BY COALESCE(b.best_percent, 0) DESC) AS rank_among_competencies,
            ROUND((PERCENT_RANK() OVER (ORDER BY COALESCE(b.best_percent, 0)) * 100)::numeric, 1)
                AS percentile
        FROM competencies c
        LEFT JOIN best b ON b.competency_id = c.competency_id
        LEFT JOIN done d ON d.competency_id = c.competency_id
        LEFT JOIN LATERAL (
            SELECT level_id, name, rank_no
            FROM levels
            WHERE COALESCE(b.best_percent, 0) BETWEEN min_percent AND max_percent
            ORDER BY rank_no DESC
            LIMIT 1
        ) lvl ON TRUE
        ORDER BY COALESCE(b.best_percent, 0) DESC, c.competency_id;
    """
    rows = execute_query(sql, (student_id, student_id), fetch_all=True)
    for r in rows:
        r['best_percent'] = _as_float(r['best_percent'])
        r['attempts'] = _as_int(r['attempts'])
        r['completed_courses'] = _as_int(r['completed_courses'])
        r['percentile'] = _as_float(r['percentile'])
        if r['last_attempt_at'] is not None:
            r['last_attempt_at'] = str(r['last_attempt_at'])
    return rows


def get_student_dashboard(student_id):
    """Агрегированный ответ для личного кабинета (один запрос на фронт)."""
    from services import bonus_service
    from services.order_service import get_order_history

    return {
        'bonus_balance': float(bonus_service.get_balance(student_id)),
        'bonus_transactions': bonus_service.list_transactions(student_id, limit=20),
        'heatmap': get_activity_heatmap(student_id),
        'skills': get_student_skills(student_id),
        'orders': get_order_history(student_id, limit=20),
    }

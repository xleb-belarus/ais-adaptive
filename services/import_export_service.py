"""
Сервис пакетного импорта и экспорта данных (CSV, JSON, XML) на чистом SQL.

Импорт вопросов полностью идемпотентен:
  * questions опирается на уникальный индекс (test_id, question_text);
  * answer_options — на option_id либо на (question_id, option_text);
  * повторный импорт того же файла обновляет данные, но не создаёт дублей.
"""

import io
import csv
import json
import xml.etree.ElementTree as ET

from db.db_manager import get_connection, release_connection, execute_query


def _upsert_question(cur, test_id, q_text, difficulty, points):
    """Вернуть question_id существующего вопроса или создать новый."""
    cur.execute("""
        INSERT INTO questions (test_id, question_text, difficulty, points)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (test_id, question_text)
        DO UPDATE SET difficulty = EXCLUDED.difficulty, points = EXCLUDED.points
        RETURNING question_id;
    """, (test_id, q_text, difficulty, points))
    return cur.fetchone()[0]


def _upsert_option(cur, question_id, option_text, is_correct, option_id=None):
    """Идемпотентно вставить/обновить вариант ответа."""
    if option_id is not None:
        cur.execute("""
            INSERT INTO answer_options (option_id, question_id, option_text, is_correct)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (option_id)
            DO UPDATE SET option_text = EXCLUDED.option_text,
                          is_correct = EXCLUDED.is_correct,
                          question_id = EXCLUDED.question_id;
        """, (int(option_id), question_id, option_text, is_correct))
    else:
        cur.execute("""
            INSERT INTO answer_options (question_id, option_text, is_correct)
            VALUES (%s, %s, %s)
            ON CONFLICT (question_id, option_text)
            DO UPDATE SET is_correct = EXCLUDED.is_correct;
        """, (question_id, option_text, is_correct))


def _sync_option_sequence(cur):
    cur.execute("""
        SELECT setval(pg_get_serial_sequence('answer_options', 'option_id'),
                      GREATEST(COALESCE((SELECT MAX(option_id) FROM answer_options), 1), 1));
    """)


def import_questions_from_json(test_id, json_data):
    """Импорт вопросов из JSON (с поддержкой option_id)."""
    data = json.loads(json_data) if isinstance(json_data, str) else json_data
    if isinstance(data, dict):
        data = data.get('questions', [])
    if not isinstance(data, list):
        raise ValueError('JSON должен содержать массив вопросов.')

    conn = get_connection()
    count = 0
    try:
        with conn.cursor() as cur:
            for item in data:
                q_text = str(item.get('question_text', '')).strip()
                if not q_text:
                    continue
                q_id = _upsert_question(
                    cur, test_id, q_text,
                    int(item.get('difficulty', 1)),
                    int(item.get('points', 5))
                )
                for opt in item.get('options', []) or []:
                    opt_text = str(opt.get('option_text', '')).strip()
                    if opt_text:
                        _upsert_option(cur, q_id, opt_text,
                                       bool(opt.get('is_correct', False)),
                                       opt.get('option_id'))
                count += 1
            _sync_option_sequence(cur)
        conn.commit()
        return count
    except Exception:
        conn.rollback()
        raise
    finally:
        release_connection(conn)


def import_questions_from_csv(test_id, csv_text):
    """
    Импорт из CSV (разделитель «;»).
    Колонки: question_text;difficulty;points;option1;is_correct1;option2;is_correct2;...
    """
    reader = csv.reader(io.StringIO(str(csv_text).strip()), delimiter=';')
    conn = get_connection()
    count = 0
    try:
        with conn.cursor() as cur:
            for row in reader:
                if not row or not row[0].strip() or row[0].lstrip().startswith('#'):
                    continue
                if row[0].strip().lower() in ('question_text', 'вопрос', 'текст_вопроса'):
                    continue
                q_text = row[0].strip()
                diff = int(row[1]) if len(row) > 1 and row[1].strip().isdigit() else 1
                pts = int(row[2]) if len(row) > 2 and row[2].strip().isdigit() else 5
                q_id = _upsert_question(cur, test_id, q_text, diff, pts)
                count += 1

                idx = 3
                while idx < len(row) - 1:
                    opt_text = row[idx].strip()
                    is_corr = row[idx + 1].strip().lower() in ('1', 'true', 'да', 'yes')
                    if opt_text:
                        _upsert_option(cur, q_id, opt_text, is_corr)
                    idx += 2
            _sync_option_sequence(cur)
        conn.commit()
        return count
    except Exception:
        conn.rollback()
        raise
    finally:
        release_connection(conn)


def import_questions_from_xml(test_id, xml_text):
    """Импорт вопросов из XML (идемпотентно, с поддержкой option_id)."""
    root = ET.fromstring(str(xml_text).strip())
    conn = get_connection()
    count = 0
    try:
        with conn.cursor() as cur:
            for q_elem in root.findall('question'):
                q_text = (q_elem.findtext('text') or '').strip()
                if not q_text:
                    continue
                q_id = _upsert_question(
                    cur, test_id, q_text,
                    int(q_elem.attrib.get('difficulty', 1)),
                    int(q_elem.attrib.get('points', 5))
                )
                count += 1
                options_elem = q_elem.find('options')
                if options_elem is not None:
                    for opt_elem in options_elem.findall('option'):
                        opt_text = (opt_elem.text or '').strip()
                        if opt_text:
                            _upsert_option(
                                cur, q_id, opt_text,
                                opt_elem.attrib.get('correct', 'false').lower() == 'true',
                                opt_elem.attrib.get('option_id')
                            )
            _sync_option_sequence(cur)
        conn.commit()
        return count
    except Exception:
        conn.rollback()
        raise
    finally:
        release_connection(conn)


def export_students_grades_data():
    sql = """
        SELECT u.user_id, u.full_name, u.email, s.group_name,
               c.title AS course_title, comp.name AS competency_name, lvl.name AS level_name,
               se.status AS enrollment_status, se.completed_modules, c.modules_count,
               ROUND((se.completed_modules::numeric * 100.0 / NULLIF(c.modules_count, 0)), 1) AS progress_percent,
               se.enrolled_at, se.last_activity
        FROM student_enrollments se
        JOIN users u ON se.student_id = u.user_id
        JOIN students s ON u.user_id = s.user_id
        JOIN courses c ON se.course_id = c.course_id
        JOIN competencies comp ON c.competency_id = comp.competency_id
        JOIN levels lvl ON c.level_id = lvl.level_id
        ORDER BY s.group_name, u.full_name;
    """
    return execute_query(sql, fetch_all=True)


def export_to_csv():
    rows = export_students_grades_data()
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow(['ID', 'ФИО Студента', 'E-mail', 'Группа', 'Курс', 'Компетенция',
                     'Уровень', 'Статус', 'Пройдено модулей', 'Всего модулей',
                     'Прогресс %', 'Дата зачисления'])
    for r in rows:
        writer.writerow([
            r['user_id'], r['full_name'], r['email'], r['group_name'],
            r['course_title'], r['competency_name'], r['level_name'],
            r['enrollment_status'], r['completed_modules'], r['modules_count'],
            r['progress_percent'], str(r['enrolled_at'])[:19]
        ])
    return output.getvalue().encode('utf-8-sig')


def export_to_json():
    rows = export_students_grades_data()
    for r in rows:
        r['enrolled_at'] = str(r['enrolled_at'])
        r['last_activity'] = str(r['last_activity'])
        r['progress_percent'] = float(r['progress_percent']) if r['progress_percent'] is not None else 0.0
    return json.dumps(rows, ensure_ascii=False, indent=2).encode('utf-8')


def export_to_xml():
    rows = export_students_grades_data()
    root = ET.Element('students_grades_report')
    for r in rows:
        item = ET.SubElement(root, 'record')
        for k, v in r.items():
            child = ET.SubElement(item, k)
            child.text = str(v)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)

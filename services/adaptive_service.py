"""
Сервис адаптивного обучения и тестирования на чистом SQL.
Реализует адаптивный алгоритм: входное тестирование -> расчет P -> определение уровня -> подбор курсов.
"""

from db.db_manager import execute_query, get_connection, release_connection

def get_competencies():
    return execute_query("SELECT competency_id, code, name, description FROM competencies ORDER BY competency_id;", fetch_all=True)

def get_levels():
    return execute_query("SELECT level_id, name, rank_no, min_percent, max_percent FROM levels ORDER BY rank_no;", fetch_all=True)

def update_level_thresholds(level_id, min_percent, max_percent):
    sql = "UPDATE levels SET min_percent = %s, max_percent = %s WHERE level_id = %s RETURNING level_id, name, min_percent, max_percent;"
    return execute_query(sql, (min_percent, max_percent, level_id), fetch_one=True, commit=True)

def get_entry_test_for_competency(competency_id):
    """Получить тест с вопросами и вариантами ответов (без правильных ответов для клиента)."""
    test = execute_query(
        "SELECT test_id, title, test_type, competency_id, pass_percent, time_limit_min "
        "FROM tests WHERE competency_id = %s AND test_type = 'ENTRY' LIMIT 1;",
        (competency_id,), fetch_one=True
    )
    if not test:
        return None
        
    test_id = test['test_id']
    questions = execute_query(
        "SELECT question_id, question_text, difficulty, points FROM questions WHERE test_id = %s ORDER BY question_id;",
        (test_id,), fetch_all=True
    )
    
    for q in questions:
        options = execute_query(
            "SELECT option_id, option_text FROM answer_options WHERE question_id = %s ORDER BY option_id;",
            (q['question_id'],), fetch_all=True
        )
        q['options'] = options
        
    test['questions'] = questions
    return test

def evaluate_adaptive_test(student_id, test_id, selected_answers):
    """
    selected_answers: dict { question_id: option_id }
    Алгоритм формулы (2.1): P = (S / S_max) * 100%
    Определение уровня L: min_percent <= P <= max_percent
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            # 1. Получаем список всех вопросов и баллы
            cur.execute("SELECT question_id, points FROM questions WHERE test_id = %s;", (test_id,))
            questions = cur.fetchall()
            
            total_score = 0
            max_score = 0
            
            for q in questions:
                q_id, pts = q[0], q[1]
                max_score += pts
                chosen_opt = selected_answers.get(str(q_id)) or selected_answers.get(q_id)
                if chosen_opt is not None:
                    cur.execute("SELECT is_correct FROM answer_options WHERE option_id = %s AND question_id = %s;", 
                                (chosen_opt, q_id))
                    row = cur.fetchone()
                    if row and row[0]:
                        total_score += pts
                        
            percentage = int(round((total_score * 100.0 / max_score))) if max_score > 0 else 0
            
            # 2. Определение уровня по пороговой шкале levels (Листинг 3.7)
            cur.execute("""
                SELECT level_id, name, rank_no FROM levels
                WHERE %s >= min_percent AND %s <= max_percent
                ORDER BY rank_no DESC LIMIT 1;
            """, (percentage, percentage))
            lvl_row = cur.fetchone()
            if not lvl_row:
                # «Дырка» в порогах уровней: выбираем БЛИЖАЙШИЙ уровень,
                # а не молча сбрасываем результат на минимальный.
                cur.execute("""
                    SELECT level_id, name, rank_no,
                           LEAST(ABS(min_percent - %s), ABS(max_percent - %s)) AS distance
                    FROM levels
                    ORDER BY distance ASC, rank_no ASC
                    LIMIT 1;
                """, (percentage, percentage))
                lvl_row = cur.fetchone()
                if not lvl_row:
                    raise ValueError('Справочник уровней не настроен.')
                print(f"[ADAPTIVE] P={percentage}% вне порогов, выбран ближайший уровень: {lvl_row[1]}")

            level_id, level_name, rank_no = lvl_row[0], lvl_row[1], lvl_row[2]
            
            # 3. Фиксация результата в test_results
            cur.execute("""
                INSERT INTO test_results (student_id, test_id, score, max_score, percentage, level_id)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING result_id;
            """, (student_id, test_id, total_score, max_score, percentage, level_id))
            result_id = cur.fetchone()[0]
            
            # 4. Подбор рекомендованных активных курсов
            cur.execute("""
                SELECT c.course_id, c.title, c.description, c.price_byn, c.modules_count,
                       comp.name AS comp_name, lvl.name AS lvl_name
                FROM courses c
                JOIN competencies comp ON c.competency_id = comp.competency_id
                JOIN levels lvl ON c.level_id = lvl.level_id
                WHERE c.competency_id = (SELECT competency_id FROM tests WHERE test_id = %s)
                  AND c.level_id = %s
                  AND c.status = 'active';
            """, (test_id, level_id))
            
            cols = [desc[0] for desc in cur.description]
            courses = [dict(zip(cols, row)) for row in cur.fetchall()]
            
            # Логирование в аудит
            cur.execute("INSERT INTO audit_logs (user_id, action, details) VALUES (%s, %s, %s::jsonb);",
                        (student_id, 'TEST_COMPLETED', 
                         f'{{"test_id": {test_id}, "score": {total_score}, "percentage": {percentage}, "level": "{level_name}"}}'))
            # Лог учебной активности для GitHub-heatmap
            cur.execute("INSERT INTO activity_logs (user_id, activity_type, ref_id, points) "
                        "VALUES (%s, 'TEST_COMPLETED', %s, 3);", (student_id, test_id))
                         
        conn.commit()
        return {
            'result_id': result_id,
            'score': total_score,
            'max_score': max_score,
            'percentage': percentage,
            'level_id': level_id,
            'level_name': level_name,
            'recommended_courses': courses
        }
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        release_connection(conn)

def get_student_test_results(student_id):
    sql = """
        SELECT tr.result_id, tr.score, tr.max_score, tr.percentage, tr.taken_at,
               t.title AS test_title, comp.name AS competency_name, lvl.name AS level_name
        FROM test_results tr
        JOIN tests t ON tr.test_id = t.test_id
        LEFT JOIN competencies comp ON t.competency_id = comp.competency_id
        LEFT JOIN levels lvl ON tr.level_id = lvl.level_id
        WHERE tr.student_id = %s
        ORDER BY tr.taken_at DESC;
    """
    return execute_query(sql, (student_id,), fetch_all=True)

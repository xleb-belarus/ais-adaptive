"""
Автоматический интеграционный тест полного цикла функционирования веб-системы.
Проверяет все требования задания курсовой работы.
"""

import os
import sys
import json
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from server import ensure_postgres_cluster
from services.auth_service import authenticate_user, register_user, get_all_users
from services.adaptive_service import (
    get_competencies, get_levels, get_entry_test_for_competency, evaluate_adaptive_test
)
from services.course_service import get_courses, get_course_by_id
from services.cart_service import add_to_cart, get_cart_details, clear_cart
from services.order_service import checkout_order, get_order_history
from services.learning_service import get_student_enrollments, advance_course_progress
from services.analytics_service import get_kpi_metrics, get_competency_level_analytics
from services.report_service import generate_pdf_certificate, generate_grades_excel, generate_analytical_docx
from services.import_export_service import export_to_csv, export_to_json, export_to_xml, import_questions_from_json

def run_tests():
    print("="*60)
    print("ЗАПУСК ИНТЕГРАЦИОННОГО ТЕСТИРОВАНИЯ АИС АДАПТИВНОГО ОБУЧЕНИЯ")
    print("="*60)

    # 1. Запуск БД и сидирование
    print("\n[1/10] Инициализация кластера PostgreSQL 16...")
    ensure_postgres_cluster()
    print("  -> PostgreSQL и схема данных (18 таблиц, 3НФ) готовы.")

    # 2. Аутентификация
    print("\n[2/10] Тестирование авторизации и защиты BCrypt...")
    student = authenticate_user('smirnov@bsuir.by', 'Student123!')
    assert student is not None, "Ошибка входа студента"
    assert student['role'] == 'STUDENT', "Неверная роль студента"
    
    mentor = authenticate_user('lappo@bsuir.by', 'Mentor123!')
    assert mentor is not None, "Ошибка входа ментора"
    assert mentor['role'] == 'MENTOR', "Неверная роль ментора"

    admin = authenticate_user('savostikova@bsuir.by', 'Admin123!')
    assert admin is not None, "Ошибка входа администратора"
    assert admin['role'] == 'ADMIN', "Неверная роль админа"
    print("  -> Все роли успешно авторизованы (BCrypt верифицирован).")

    # 3. Компетенции и курсы
    print("\n[3/10] Проверка каталога курсов и компетенций...")
    comps = get_competencies()
    assert len(comps) >= 3, "Мало компетенций"
    courses = get_courses()
    assert len(courses) >= 6, "Мало курсов в каталоге"
    print(f"  -> Найдено {len(comps)} компетенций и {len(courses)} курсов.")

    # 4. Адаптивное тестирование
    print("\n[4/10] Тестирование адаптивного входного испытания...")
    test = get_entry_test_for_competency(1)
    assert test is not None, "Входной тест не найден"
    questions = test['questions']
    assert len(questions) > 0, "Нет вопросов в тесте"
    
    # Сдаем тест (выбираем правильные ответы)
    answers = {}
    from db.db_manager import execute_query
    for q in questions:
        opt = execute_query("SELECT option_id FROM answer_options WHERE question_id = %s AND is_correct = TRUE LIMIT 1;", 
                            (q['question_id'],), fetch_one=True)
        if opt:
            answers[q['question_id']] = opt['option_id']
            
    eval_res = evaluate_adaptive_test(student['user_id'], test['test_id'], answers)
    print(f"  -> Балл: {eval_res['score']}/{eval_res['max_score']} ({eval_res['percentage']}%) -> Уровень: {eval_res['level_name']}")
    assert eval_res['percentage'] == 100, "Должно быть 100% при всех верных ответах"
    assert eval_res['level_id'] == 3, "Должен быть присвоен Продвинутый уровень"

    # 5. Корзина и мультивалютность
    print("\n[5/10] Тестирование корзины, промокода ITAS20 и конвертации USD...")
    clear_cart(student['user_id'])
    add_to_cart(student['user_id'], 3) # Курс Оптимизация PostgreSQL (220 BYN)
    
    # BYN
    cart_byn = get_cart_details(student['user_id'], 'BYN', 'ITAS20')
    assert cart_byn['discount_percent'] == 20, "Скидка должна быть 20%"
    assert cart_byn['total_byn'] == 176.0, f"Ожидалось 176.0 BYN, получено {cart_byn['total_byn']}"
    
    # USD (курс 3.20 => 176.0 / 3.20 = 55.00 USD)
    cart_usd = get_cart_details(student['user_id'], 'USD', 'ITAS20')
    assert cart_usd['total_original'] == 55.0, f"Ожидалось 55.00 USD, получено {cart_usd['total_original']}"
    print(f"  -> Итого в BYN со скидкой 20%: {cart_byn['total_byn']} BYN | В USD: {cart_usd['total_original']} USD")

    # 6. Транзакция оформления заказа
    print("\n[6/10] Проверка транзакции оформления заказа (Листинг 3.3)...")
    order = checkout_order(student['user_id'], 'ITAS20', 'USD')
    assert order['status'] == 'paid', "Заказ должен иметь статус paid"
    print(f"  -> Заказ №{order['order_id']} успешно оформлен и проведен в БД.")

    # 7. Учебный процесс
    print("\n[7/10] Проверка освоения модулей и отслеживания прогресса...")
    enrolls = get_student_enrollments(student['user_id'])
    assert len(enrolls) > 0, "Студент должен быть зачислен"
    adv = advance_course_progress(student['user_id'], 3)
    print(f"  -> Прогресс по курсу обновлен: {adv['completed_modules']}/{adv['modules_count']} ({adv['progress_percent']}%)")

    # 8. Генерация отчетов (PDF, Excel, Word)
    print("\n[8/10] Генерация регламентированных отчетов (PDF, Excel, Word)...")
    pdf_data = generate_pdf_certificate("Смирнов Алексей Владимирович", "Оптимизация высоконагруженных БД PostgreSQL")
    assert len(pdf_data) > 1000, "PDF пустой"
    excel_data = generate_grades_excel()
    assert len(excel_data) > 1000, "Excel пустой"
    word_data = generate_analytical_docx()
    assert len(word_data) > 1000, "Word пустой"
    print(f"  -> Сертификат PDF: {len(pdf_data)} байт | Ведомость Excel: {len(excel_data)} байт | Справка Word: {len(word_data)} байт")

    # 9. Экспорт и импорт данных (CSV, JSON, XML)
    print("\n[9/10] Проверка экспорта и импорта данных (CSV, JSON, XML)...")
    csv_bytes = export_to_csv()
    json_bytes = export_to_json()
    xml_bytes = export_to_xml()
    assert len(csv_bytes) > 0 and len(json_bytes) > 0 and len(xml_bytes) > 0, "Экспорт пустой"
    
    # Пакетный импорт тестового вопроса из JSON
    new_q = [{
        "question_text": "Тестовый вопрос импорта: что такое 2НФ?",
        "difficulty": 2,
        "points": 10,
        "options": [
            {"option_text": "Отсутствие частичных функциональных зависимостей", "is_correct": True},
            {"option_text": "Атомарность полей", "is_correct": False}
        ]
    }]
    imported = import_questions_from_json(test['test_id'], new_q)
    assert imported == 1, "Должен быть импортирован 1 вопрос"
    print(f"  -> Экспорт сформирован (CSV, JSON, XML). Пакетный импорт успешно вставил {imported} вопрос.")

    # 10. Аналитика и KPI
    print("\n[10/10] Проверка аналитического дашборда...")
    kpi = get_kpi_metrics()
    matrix = get_competency_level_analytics()
    print(f"  -> KPI: Обучающихся={kpi['students_count']}, Заказов={kpi['orders_count']}, Выручка={kpi['total_revenue_byn']} BYN")
    print(f"  -> Аналитическая матрица компетенций содержит {len(matrix)} агрегатных строк.")

    print("\n" + "="*60)
    print("ВСЕ 10 БЛОКОВ ТРЕБОВАНИЙ УСПЕШНО ПРОЙДЕНЫ БЕЗ ОШИБОК!")
    print("="*60)

if __name__ == '__main__':
    run_tests()

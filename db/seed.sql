-- ==============================================================================
-- СИДИРОВАНИЕ НАЧАЛЬНЫХ ДАННЫХ ДЛЯ АИС АДАПТИВНОГО ОБУЧЕНИЯ
-- ==============================================================================

-- 1. Уровни подготовки (Шкала компетенций по методике БГУИР)
INSERT INTO levels (level_id, name, rank_no, min_percent, max_percent) VALUES
(1, 'Начальный', 1, 0, 49),
(2, 'Базовый', 2, 50, 74),
(3, 'Продвинутый', 3, 75, 100)
ON CONFLICT (level_id) DO NOTHING;

SELECT setval('levels_level_id_seq', (SELECT MAX(level_id) FROM levels));

-- 2. Валюты (котировки относительно базовой валюты BYN)
-- 1 USD = 3.20 BYN  =>  exchange_rate_to_byn = 3.2000
-- 100 RUB = 3.30 BYN => 1 RUB = 0.0330 BYN
-- 1 BYN = 1.0000 BYN
INSERT INTO currencies (currency_code, exchange_rate_to_byn, updated_at) VALUES
('BYN', 1.0000, NOW()),
('USD', 3.2000, NOW()),
('RUB', 0.0350, NOW())
ON CONFLICT (currency_code) DO UPDATE
SET exchange_rate_to_byn = EXCLUDED.exchange_rate_to_byn, updated_at = NOW();

-- 3. Промокоды на скидку
INSERT INTO discounts (promo_code, discount_percent, valid_from, valid_to, is_active) VALUES
('ITAS20', 20, '2026-01-01', '2027-12-31', TRUE),
('BSUIR10', 10, '2026-01-01', '2027-12-31', TRUE),
('ADAPTIVE50', 50, '2026-01-01', '2027-12-31', TRUE)
ON CONFLICT (promo_code) DO NOTHING;

-- 4. Компетенции
INSERT INTO competencies (competency_id, code, name, description) VALUES
(1, 'DBMS_SQL', 'Разработка и оптимизация баз данных', 'Проектирование реляционных схем, нормализация (1НФ-3НФ), SQL-запросы, индексация и транзакции ACID.'),
(2, 'FULLSTACK_WEB', 'Проектирование веб-приложений', 'Клиент-серверная архитектура, REST API, Single Page Applications, безопасность OWASP и интеграция сервисов.'),
(3, 'ALGO_DATA', 'Алгоритмы и структуры данных', 'Вычислительная сложность O(n), структуры данных, графы, деревья поиска и алгоритмы сортировки.')
ON CONFLICT (competency_id) DO NOTHING;

SELECT setval('competencies_competency_id_seq', (SELECT MAX(competency_id) FROM competencies));

-- 5. Пользователи: главный администратор — Савостикова Е.Д., менторы — Лаппо, студент — Смирнов
-- Пароль admin@bsuir.by:  Mentor123!   (учебный аккаунт ментора)
-- Пароль lappo@bsuir.by:  Mentor123!
-- Пароль smirnov@bsuir.by: Student123!
-- Пароль savostikova@bsuir.by: Admin123!  (главный администратор)
INSERT INTO users (user_id, email, password_hash, full_name, role, preferred_language, is_active, is_verified) VALUES
(1, 'admin@bsuir.by', '$2b$12$xRlT.lqY9fc.V/AQNHXvqOEgzSNz2sgTh/UXQGoa8r/ZHwJmiSsJW', 'Лаппо Александр Иванович (Ментор)', 'MENTOR', 'ru', TRUE, TRUE),
(2, 'lappo@bsuir.by', '$2b$12$xRlT.lqY9fc.V/AQNHXvqOEgzSNz2sgTh/UXQGoa8r/ZHwJmiSsJW', 'Лаппо А. И. (Консультант/Ментор)', 'MENTOR', 'ru', TRUE, TRUE),
(3, 'smirnov@bsuir.by', '$2b$12$lkfm4saBH8LpoXdJ6LkhCuqz2qLPxnP2XhzjO19pcolUqemgUC.y6', 'Смирнов Алексей Владимирович', 'STUDENT', 'ru', TRUE, TRUE),
(4, 'savostikova@bsuir.by', '$2b$12$LSczRghzLDvY4MHgWguU1eVhqIZoarjKiknWRf8UkbmC2tkwj2Tpe', 'Савостикова Екатерина Дмитриевна', 'ADMIN', 'ru', TRUE, TRUE)
ON CONFLICT (user_id) DO UPDATE SET
    role = EXCLUDED.role,
    is_active = TRUE,
    is_verified = TRUE;

SELECT setval('users_user_id_seq', (SELECT MAX(user_id) FROM users));

-- Заполнение специализаций менторов и студентов
INSERT INTO mentors (user_id, position, department, specialization) VALUES
(1, 'Преподаватель', 'Кафедра ИТАС', 'Информационные системы и технологии'),
(2, 'Доцент, к.т.н.', 'Кафедра ИТАС', 'Системы управления базами данных и проектирование ПО')
ON CONFLICT (user_id) DO NOTHING;

INSERT INTO students (user_id, group_name, enrolled_at) VALUES
(3, '420604', '2024-09-01 09:00:00'),
(4, '420604', '2024-09-01 09:00:00')
ON CONFLICT (user_id) DO NOTHING;

-- 6. Учебные курсы
INSERT INTO courses (course_id, title, description, competency_id, level_id, mentor_id, price_byn, modules_count, status) VALUES
-- Компетенция 1: Базы данных
(1, 'Введение в реляционные СУБД и основы SQL', 'Базовые концепции таблиц, типов данных, простых SELECT-запросов, фильтрации WHERE и сортировки ORDER BY.', 1, 1, 2, 120.00, 3, 'active'),
(2, 'Реляционное моделирование и нормализация до 3НФ', 'Глубокое изучение функциональных зависимостей, 1НФ, 2НФ, 3НФ, построения ER-диаграмм Чена и проектирования ключей.', 1, 2, 2, 160.00, 4, 'active'),
(3, 'Оптимизация высоконагруженных БД PostgreSQL', 'Планы выполнения EXPLAIN ANALYZE, B-Tree индексы, транзакции ACID, оконные аналитические функции и партиционирование.', 1, 3, 2, 220.00, 5, 'active'),

-- Компетенция 2: Веб-разработка
(4, 'Основы веб-технологий: HTML5, CSS3 и JavaScript', 'Вёрстка адаптивных интерфейсов, семантика HTML5, стилизация CSS3 Flexbox/Grid и базовый синтаксис JS.', 2, 1, 2, 110.00, 3, 'active'),
(5, 'Разработка клиент-серверных REST API на чистом SQL', 'Построение архитектуры MVC, обработка HTTP-запросов, аутентификация по токенам и защита от SQL-инъекций.', 2, 2, 2, 180.00, 4, 'active'),
(6, 'Архитектура распределенных веб-систем и безопасность OWASP', 'Проектирование высоконадёжных сервисов, аудит безопасности, защита от XSS/CSRF, кэширование и мониторинг.', 2, 3, 2, 250.00, 5, 'active'),

-- Компетенция 3: Алгоритмы
(7, 'Базовые алгоритмы и структуры данных', 'Массивы, списки, стек, очередь и алгоритмы линейного поиска и сортировки пузырьком/вставками.', 3, 1, 2, 95.00, 3, 'active'),
(8, 'Продвинутые структуры данных: деревья и хэш-таблицы', 'Бинарные деревья поиска, красно-чёрные деревья, хеширование, коллизии и эффективный поиск O(1).', 3, 2, 2, 150.00, 4, 'active'),
(9, 'Алгоритмы на графах и динамическое программирование', 'Поиск в глубину (DFS), поиск в ширину (BFS), алгоритм Дейкстры, задачи о рюкзаке и оптимальном пути.', 3, 3, 2, 230.00, 5, 'active')
ON CONFLICT (course_id) DO NOTHING;

SELECT setval('courses_course_id_seq', (SELECT MAX(course_id) FROM courses));

-- 7. Модули для курсов
INSERT INTO course_modules (module_id, course_id, order_num, title, description) VALUES
-- Курс 1: Введение в SQL
(1, 1, 1, 'Модуль 1. Архитектура реляционных баз данных', 'Понятие таблицы, строки, первичного ключа и реляционной целостности.'),
(2, 1, 2, 'Модуль 2. Базовые запросы выборки данных (SELECT)', 'Фильтрация строк оператором WHERE, логические условия AND/OR/NOT, сортировка ORDER BY.'),
(3, 1, 3, 'Модуль 3. Агрегатные функции и группировка данных', 'Функции COUNT, SUM, AVG, MIN, MAX и секция GROUP BY с фильтром HAVING.'),

-- Курс 2: Нормализация 3НФ
(4, 2, 1, 'Модуль 1. Аномалии обновления и избыточность данных', 'Примеры аномалий вставки, модификации и удаления в ненормализованных отношениях.'),
(5, 2, 2, 'Модуль 2. Первая и вторая нормальные формы (1НФ, 2НФ)', 'Атомарность атрибутов, устранение повторяющихся групп и неполных функциональных зависимостей.'),
(6, 2, 3, 'Модуль 3. Третья нормальная форма (3НФ)', 'Устранение транзитивных зависимостей. Примеры декомпозиции таблиц.'),
(7, 2, 4, 'Модуль 4. Концептуальное проектирование в нотации Питера Чена', 'Сущности, атрибуты, связи 1:1, 1:N, M:N и правила их трансформации в таблицы.'),

-- Курс 3: Оптимизация PostgreSQL
(8, 3, 1, 'Модуль 1. Архитектура СУБД PostgreSQL и процесс выполнения запроса', 'Парсер, переписыватель, планировщик и исполнитель запросов. Чтение планов EXPLAIN ANALYZE.'),
(9, 3, 2, 'Модуль 2. Индексирование: B-Tree, Hash, GiST, GIN', 'Принципы работы индексов, селективность, предотвращение Sequential Scan и составные индексы.'),
(10, 3, 3, 'Модуль 3. Уровни изоляции транзакций и многоверсионность MVCC', 'Read Committed, Repeatable Read, Serializable. Блокировки строк и таблиц.'),
(11, 3, 4, 'Модуль 4. Оконные функции и аналитический SQL', 'Секция OVER(PARTITION BY ... ORDER BY ...), ранжирующие и агрегатные оконные функции.'),
(12, 3, 5, 'Модуль 5. Оптимизация хранения и секционирование таблиц', 'Декларативное секционирование по диапазонам и спискам, обслуживание VACUUM.')
ON CONFLICT (module_id) DO NOTHING;

SELECT setval('course_modules_module_id_seq', (SELECT MAX(module_id) FROM course_modules));

-- 8. Банк входных адаптивных тестов
INSERT INTO tests (test_id, title, test_type, competency_id, course_id, pass_percent, time_limit_min) VALUES
(1, 'Входной адаптивный тест: Реляционные СУБД и SQL', 'ENTRY', 1, NULL, 50, 10),
(2, 'Входной адаптивный тест: Веб-технологии и архитектура', 'ENTRY', 2, NULL, 50, 10),
(3, 'Входной адаптивный тест: Алгоритмы и структуры данных', 'ENTRY', 3, NULL, 50, 10),
(4, 'Итоговый контроль по курсу: Оптимизация PostgreSQL', 'INTERMEDIATE', 1, 3, 70, 15)
ON CONFLICT (test_id) DO NOTHING;

SELECT setval('tests_test_id_seq', (SELECT MAX(test_id) FROM tests));

-- 9. Вопросы для теста 1 (Реляционные СУБД и SQL)
INSERT INTO questions (question_id, test_id, question_text, difficulty, points) VALUES
(1, 1, 'Какое свойство транзакции в реляционной СУБД гарантирует, что она будет выполнена полностью либо не выполнена вовсе?', 1, 10),
(2, 1, 'Какое требование предъявляется к отношению для соответствия первой нормальной форме (1НФ)?', 1, 10),
(3, 1, 'В чем заключается требование третьей нормальной формы (3НФ)?', 2, 15),
(4, 1, 'Какой тип индекса по умолчанию создается в PostgreSQL для первичных и уникальных ключей?', 2, 15),
(5, 1, 'Какая команда используется в PostgreSQL для анализа фактического времени и плана выполнения SQL-запроса?', 3, 20),
(6, 1, 'Какое действие выполнит ограничение ON DELETE CASCADE при удалении родительской записи?', 2, 15),
(7, 1, 'Какой уровень изоляции транзакций в PostgreSQL предотвращает аномалию «грязного чтения» (Dirty Read) и является уровнем по умолчанию?', 3, 15)
ON CONFLICT (question_id) DO NOTHING;

SELECT setval('questions_question_id_seq', (SELECT MAX(question_id) FROM questions));

-- 10. Варианты ответов к вопросам
INSERT INTO answer_options (question_id, option_text, is_correct) VALUES
-- Вопрос 1 (Атомарность)
(1, 'Atomicity (Атомарность)', TRUE),
(1, 'Consistency (Согласованность)', FALSE),
(1, 'Isolation (Изолированность)', FALSE),
(1, 'Durability (Долговечность)', FALSE),

-- Вопрос 2 (1НФ)
(2, 'Все атрибуты должны быть атомарными (неделимыми)', TRUE),
(2, 'В таблице не должно быть внешних ключей', FALSE),
(2, 'Каждое неключевое поле должно зависеть только от половины составного ключа', FALSE),
(2, 'Таблица должна содержать массив значений в одной ячейке', FALSE),

-- Вопрос 3 (3НФ)
(3, 'Отсутствие транзитивных функциональных зависимостей неключевых атрибутов от первичного ключа', TRUE),
(3, 'Все поля должны быть строковыми типами VARCHAR', FALSE),
(3, 'Наличие хотя бы трех первичных ключей в таблице', FALSE),
(3, 'Таблица должна содержать ровно 3 столбца', FALSE),

-- Вопрос 4 (B-Tree)
(4, 'B-Tree (сбалансированное дерево)', TRUE),
(4, 'Hash (хэш-таблица)', FALSE),
(4, 'GiST (обобщенное поисковое дерево)', FALSE),
(4, 'GIN (инвертированный индекс)', FALSE),

-- Вопрос 5 (EXPLAIN ANALYZE)
(5, 'EXPLAIN ANALYZE', TRUE),
(5, 'SHOW PROFILE', FALSE),
(5, 'DEBUG EXECUTION', FALSE),
(5, 'OPTIMIZE TABLE', FALSE),

-- Вопрос 6 (CASCADE)
(6, 'Автоматически удалит все связанные дочерние записи', TRUE),
(6, 'Вызовет ошибку и заблокирует операцию удаления', FALSE),
(6, 'Установит значения внешних ключей в NULL', FALSE),
(6, 'Переместит дочерние строки в системный архив', FALSE),

-- Вопрос 7 (Read Committed)
(7, 'Read Committed', TRUE),
(7, 'Read Uncommitted', FALSE),
(7, 'Repeatable Read', FALSE),
(7, 'Serializable', FALSE)
ON CONFLICT (question_id, option_text) DO UPDATE SET is_correct = EXCLUDED.is_correct;

-- Добавим контрольный пример сдачи теста для демонстрации (Студент Смирнов, 85%, Продвинутый)
INSERT INTO test_results (result_id, student_id, test_id, score, max_score, percentage, level_id, taken_at) VALUES
(1, 3, 1, 85, 100, 85, 3, NOW() - INTERVAL '2 days')
ON CONFLICT (result_id) DO NOTHING;

SELECT setval('test_results_result_id_seq', (SELECT MAX(result_id) FROM test_results));

-- Назначение курса по итогам теста
INSERT INTO student_enrollments (enrollment_id, student_id, course_id, result_id, status, completed_modules, enrolled_at, last_activity) VALUES
(1, 3, 3, 1, 'in_progress', 2, NOW() - INTERVAL '2 days', NOW())
ON CONFLICT (student_id, course_id) DO NOTHING;

SELECT setval('student_enrollments_enrollment_id_seq', (SELECT MAX(enrollment_id) FROM student_enrollments));

-- ==============================================================================
-- 11. ДЕМОНСТРАЦИОННЫЕ ДАННЫЕ ЛИЧНОГО КАБИНЕТА (бонусы и активность)
-- Все вставки идемпотентны и не сбрасывают реальные начисления при перезапуске.
-- ==============================================================================
INSERT INTO bonus_transactions (student_id, amount, reason, balance_after, comment, created_at)
SELECT 4, 25.00, 'ADMIN_ADJUST', 25.00, 'Стартовый бонус демонстрационного аккаунта', NOW() - INTERVAL '3 days'
WHERE NOT EXISTS (
    SELECT 1 FROM bonus_transactions
    WHERE student_id = 4 AND reason = 'ADMIN_ADJUST' AND comment LIKE 'Стартовый бонус%'
);

-- Сверка баланса с журналом бонусных транзакций (инвариант целостности)
UPDATE users u
SET bonus_balance = COALESCE((
        SELECT SUM(bt.amount) FROM bonus_transactions bt WHERE bt.student_id = u.user_id
    ), 0)
WHERE EXISTS (SELECT 1 FROM bonus_transactions bt WHERE bt.student_id = u.user_id);

INSERT INTO activity_logs (activity_id, user_id, activity_type, ref_id, points, created_at) VALUES
(1, 4, 'LOGIN', NULL, 1, NOW() - INTERVAL '1 day'),
(2, 4, 'COURSE_VIEW', 1, 1, NOW() - INTERVAL '1 day'),
(3, 4, 'MODULE_COMPLETED', 1, 2, NOW() - INTERVAL '2 day'),
(4, 4, 'TEST_COMPLETED', 1, 3, NOW() - INTERVAL '4 day'),
(5, 4, 'COURSE_VIEW', 3, 1, NOW() - INTERVAL '9 day'),
(6, 4, 'MODULE_COMPLETED', 3, 2, NOW() - INTERVAL '12 day'),
(7, 4, 'MODULE_COMPLETED', 3, 2, NOW() - INTERVAL '18 day'),
(8, 4, 'ORDER_PAID', NULL, 2, NOW() - INTERVAL '25 day'),
(9, 4, 'LOGIN', NULL, 1, NOW() - INTERVAL '33 day'),
(10, 4, 'TEST_COMPLETED', 1, 3, NOW() - INTERVAL '47 day'),
(11, 3, 'MODULE_COMPLETED', 3, 2, NOW() - INTERVAL '1 day'),
(12, 3, 'MODULE_COMPLETED', 3, 2, NOW() - INTERVAL '3 day')
ON CONFLICT (activity_id) DO NOTHING;

SELECT setval('activity_logs_activity_id_seq', (SELECT MAX(activity_id) FROM activity_logs));
SELECT setval('bonus_transactions_bonus_tx_id_seq', (SELECT MAX(bonus_tx_id) FROM bonus_transactions));


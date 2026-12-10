-- ==============================================================================
-- СХЕМА БАЗЫ ДАННЫХ: АИС АДАПТИВНОГО ОБУЧЕНИЯ (PostgreSQL 15)
-- Проектирование: 3-я нормальная форма (3НФ), строгие ограничения целостности (ACID)
-- Разработано для кафедры ИТАС БГУИР
-- ==============================================================================

-- 1. Справочник квалификационных уровней
CREATE TABLE IF NOT EXISTS levels (
    level_id SERIAL PRIMARY KEY,
    name VARCHAR(50) NOT NULL UNIQUE,
    rank_no INT NOT NULL CHECK (rank_no > 0),
    min_percent SMALLINT NOT NULL CHECK (min_percent >= 0 AND min_percent <= 100),
    max_percent SMALLINT NOT NULL CHECK (max_percent >= 0 AND max_percent <= 100),
    CONSTRAINT chk_level_range CHECK (min_percent <= max_percent)
);

-- 2. Пользователи системы (базовая учетная запись)
CREATE TABLE IF NOT EXISTS users (
    user_id BIGSERIAL PRIMARY KEY,
    email VARCHAR(120) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    role VARCHAR(20) NOT NULL CHECK (role IN ('STUDENT', 'MENTOR', 'ADMIN')),
    preferred_language VARCHAR(5) NOT NULL DEFAULT 'ru' CHECK (preferred_language IN ('ru', 'en')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_verified BOOLEAN NOT NULL DEFAULT TRUE,
    bonus_balance NUMERIC(10,2) NOT NULL DEFAULT 0,
    session_version INT NOT NULL DEFAULT 0,
    last_login_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 3. Специализация: Студенты
CREATE TABLE IF NOT EXISTS students (
    user_id BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    group_name VARCHAR(100),
    enrolled_at TIMESTAMP DEFAULT NOW()
);

-- 4. Специализация: Менторы (Преподаватели)
CREATE TABLE IF NOT EXISTS mentors (
    user_id BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    position VARCHAR(100),
    department VARCHAR(150),
    specialization VARCHAR(150)
);

-- 5. Справочник профессиональных компетенций
CREATE TABLE IF NOT EXISTS competencies (
    competency_id SERIAL PRIMARY KEY,
    code VARCHAR(50) NOT NULL UNIQUE,
    name VARCHAR(150) NOT NULL,
    description TEXT
);

-- 6. Каталог курсов
CREATE TABLE IF NOT EXISTS courses (
    course_id BIGSERIAL PRIMARY KEY,
    title VARCHAR(200) NOT NULL,
    description TEXT,
    competency_id INT NOT NULL REFERENCES competencies(competency_id) ON DELETE RESTRICT,
    level_id INT NOT NULL REFERENCES levels(level_id) ON DELETE RESTRICT,
    mentor_id BIGINT NOT NULL REFERENCES mentors(user_id) ON DELETE RESTRICT,
    price_byn NUMERIC(10, 2) NOT NULL CHECK (price_byn >= 0),
    modules_count SMALLINT NOT NULL CHECK (modules_count > 0),
    status VARCHAR(20) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'archived')),
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
    deleted_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 7. Модули курса (содержательные разделы)
CREATE TABLE IF NOT EXISTS course_modules (
    module_id BIGSERIAL PRIMARY KEY,
    course_id BIGINT NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    order_num SMALLINT NOT NULL CHECK (order_num > 0),
    title VARCHAR(200) NOT NULL,
    description TEXT
);

-- 8. Банк тестов (входные адаптивные и промежуточные)
CREATE TABLE IF NOT EXISTS tests (
    test_id BIGSERIAL PRIMARY KEY,
    title VARCHAR(200) NOT NULL,
    test_type VARCHAR(20) NOT NULL CHECK (test_type IN ('ENTRY', 'INTERMEDIATE')),
    competency_id INT REFERENCES competencies(competency_id) ON DELETE RESTRICT,
    course_id BIGINT REFERENCES courses(course_id) ON DELETE CASCADE,
    pass_percent SMALLINT NOT NULL DEFAULT 60 CHECK (pass_percent >= 0 AND pass_percent <= 100),
    time_limit_min SMALLINT NOT NULL DEFAULT 15 CHECK (time_limit_min > 0)
);

-- 9. Вопросы тестов
CREATE TABLE IF NOT EXISTS questions (
    question_id BIGSERIAL PRIMARY KEY,
    test_id BIGINT NOT NULL REFERENCES tests(test_id) ON DELETE CASCADE,
    question_text TEXT NOT NULL,
    difficulty SMALLINT NOT NULL DEFAULT 1 CHECK (difficulty BETWEEN 1 AND 3),
    points SMALLINT NOT NULL DEFAULT 5 CHECK (points > 0)
);

-- 10. Варианты ответов к вопросам
CREATE TABLE IF NOT EXISTS answer_options (
    option_id BIGSERIAL PRIMARY KEY,
    question_id BIGINT NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    option_text TEXT NOT NULL,
    is_correct BOOLEAN NOT NULL DEFAULT FALSE
);

-- 11. Результаты тестирования
CREATE TABLE IF NOT EXISTS test_results (
    result_id BIGSERIAL PRIMARY KEY,
    student_id BIGINT NOT NULL REFERENCES students(user_id) ON DELETE CASCADE,
    test_id BIGINT NOT NULL REFERENCES tests(test_id) ON DELETE RESTRICT,
    score INT NOT NULL CHECK (score >= 0),
    max_score INT NOT NULL CHECK (max_score >= 0),
    percentage SMALLINT NOT NULL CHECK (percentage BETWEEN 0 AND 100),
    level_id INT REFERENCES levels(level_id) ON DELETE RESTRICT,
    taken_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 12. Назначения и зачисление на курсы
CREATE TABLE IF NOT EXISTS student_enrollments (
    enrollment_id BIGSERIAL PRIMARY KEY,
    student_id BIGINT NOT NULL REFERENCES students(user_id) ON DELETE CASCADE,
    course_id BIGINT NOT NULL REFERENCES courses(course_id) ON DELETE RESTRICT,
    result_id BIGINT REFERENCES test_results(result_id) ON DELETE SET NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'assigned' CHECK (status IN ('assigned', 'in_progress', 'completed')),
    completed_modules SMALLINT NOT NULL DEFAULT 0 CHECK (completed_modules >= 0),
    enrolled_at TIMESTAMP NOT NULL DEFAULT NOW(),
    last_activity TIMESTAMP DEFAULT NOW(),
    CONSTRAINT uq_student_course_enroll UNIQUE (student_id, course_id)
);

-- 13. Справочник валют и обменных курсов относительно BYN
CREATE TABLE IF NOT EXISTS currencies (
    currency_code VARCHAR(3) PRIMARY KEY CHECK (currency_code IN ('BYN', 'RUB', 'USD')),
    exchange_rate_to_byn NUMERIC(10, 4) NOT NULL CHECK (exchange_rate_to_byn > 0),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 14. Скидки и промокоды
CREATE TABLE IF NOT EXISTS discounts (
    discount_id SERIAL PRIMARY KEY,
    promo_code VARCHAR(50) NOT NULL UNIQUE,
    discount_percent SMALLINT NOT NULL CHECK (discount_percent > 0 AND discount_percent <= 100),
    valid_from DATE NOT NULL,
    valid_to DATE NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT chk_discount_dates CHECK (valid_from <= valid_to)
);

-- 15. Корзина курсов
CREATE TABLE IF NOT EXISTS cart_items (
    cart_item_id BIGSERIAL PRIMARY KEY,
    student_id BIGINT NOT NULL REFERENCES students(user_id) ON DELETE CASCADE,
    course_id BIGINT NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    added_at TIMESTAMP NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_student_course_cart UNIQUE (student_id, course_id)
);

-- 16. Заголовки заказов
CREATE TABLE IF NOT EXISTS orders (
    order_id BIGSERIAL PRIMARY KEY,
    student_id BIGINT NOT NULL REFERENCES students(user_id) ON DELETE RESTRICT,
    discount_id INT REFERENCES discounts(discount_id) ON DELETE SET NULL,
    currency_code VARCHAR(3) NOT NULL REFERENCES currencies(currency_code) ON DELETE RESTRICT,
    total_amount_original NUMERIC(10, 2) NOT NULL CHECK (total_amount_original >= 0),
    total_amount_byn NUMERIC(10, 2) NOT NULL CHECK (total_amount_byn >= 0),
    bonus_used_byn NUMERIC(10, 2) NOT NULL DEFAULT 0 CHECK (bonus_used_byn >= 0),
    bonus_earned_byn NUMERIC(10, 2) NOT NULL DEFAULT 0 CHECK (bonus_earned_byn >= 0),
    status VARCHAR(20) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid', 'cancelled')),
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 17. Позиции заказа
CREATE TABLE IF NOT EXISTS order_items (
    order_item_id BIGSERIAL PRIMARY KEY,
    order_id BIGINT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    course_id BIGINT NOT NULL REFERENCES courses(course_id) ON DELETE RESTRICT,
    price_byn NUMERIC(10, 2) NOT NULL CHECK (price_byn >= 0),
    price_original NUMERIC(10, 2),
    discount_byn NUMERIC(10, 2) NOT NULL DEFAULT 0 CHECK (discount_byn >= 0),
    bonus_byn NUMERIC(10, 2) NOT NULL DEFAULT 0 CHECK (bonus_byn >= 0)
);

-- 18. Журнал системного аудита и действий
CREATE TABLE IF NOT EXISTS audit_logs (
    log_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    action VARCHAR(100) NOT NULL,
    details JSONB,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- ==============================================================================
-- ИНДЕКСЫ ДЛЯ УСКОРЕНИЯ ВЫБОРОК И ПОИСКА
-- ==============================================================================
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_courses_comp_level ON courses(competency_id, level_id) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_results_student_id ON test_results(student_id);
CREATE INDEX IF NOT EXISTS idx_cart_student_id ON cart_items(student_id);
CREATE INDEX IF NOT EXISTS idx_orders_student_created ON orders(student_id, created_at DESC);

-- ==============================================================================
-- ДОПОЛНИТЕЛЬНЫЕ ОБЪЕКТЫ (миграция 2026-12): верификация e-mail, бонусы, активность
-- Для уже развёрнутой БД те же изменения применяет db/migrations.sql
-- ==============================================================================

-- 19. Одноразовые коды подтверждения e-mail / сброса пароля
CREATE TABLE IF NOT EXISTS verification_codes (
    code_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    purpose VARCHAR(20) NOT NULL CHECK (purpose IN ('verify_email', 'reset_password')),
    code_hash VARCHAR(128) NOT NULL,
    attempts SMALLINT NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    expires_at TIMESTAMP NOT NULL,
    used_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 20. Бонусные транзакции
CREATE TABLE IF NOT EXISTS bonus_transactions (
    bonus_tx_id BIGSERIAL PRIMARY KEY,
    student_id BIGINT NOT NULL REFERENCES students(user_id) ON DELETE CASCADE,
    order_id BIGINT REFERENCES orders(order_id) ON DELETE SET NULL,
    course_id BIGINT REFERENCES courses(course_id) ON DELETE SET NULL,
    amount NUMERIC(10,2) NOT NULL CHECK (amount <> 0),
    reason VARCHAR(30) NOT NULL CHECK (reason IN ('CASHBACK', 'COURSE_COMPLETION', 'SPEND', 'ADMIN_ADJUST')),
    balance_after NUMERIC(10,2) NOT NULL CHECK (balance_after >= 0),
    comment VARCHAR(255),
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 21. Лог учебной активности (GitHub-heatmap и матрица навыков)
CREATE TABLE IF NOT EXISTS activity_logs (
    activity_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    activity_type VARCHAR(30) NOT NULL,
    ref_id BIGINT,
    points SMALLINT NOT NULL DEFAULT 1 CHECK (points > 0),
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Уникальные индексы uq_questions_test_text / uq_answer_options_question_text
-- создаются в db/migrations.sql ПОСЛЕ удаления дублей, накопленных старыми прогонами seed.
CREATE INDEX IF NOT EXISTS idx_verif_user_purpose ON verification_codes(user_id, purpose, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_bonus_student_created ON bonus_transactions(student_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_bonus_course_reward
    ON bonus_transactions(student_id, course_id) WHERE reason = 'COURSE_COMPLETION';
CREATE INDEX IF NOT EXISTS idx_activity_user_created ON activity_logs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_status_created ON orders(status, created_at DESC);

-- 22. Журнал отправки писем (контроль доставки SMTP)
CREATE TABLE IF NOT EXISTS email_logs (
    email_log_id BIGSERIAL PRIMARY KEY,
    recipient VARCHAR(190) NOT NULL,
    subject VARCHAR(255) NOT NULL,
    email_type VARCHAR(40) NOT NULL DEFAULT 'GENERAL',
    status VARCHAR(10) NOT NULL CHECK (status IN ('SENT', 'FAILED')),
    error_message TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 23. Заявки менторов на редактирование/удаление курсов
CREATE TABLE IF NOT EXISTS course_requests (
    request_id BIGSERIAL PRIMARY KEY,
    course_id BIGINT NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    mentor_id BIGINT NOT NULL REFERENCES mentors(user_id) ON DELETE CASCADE,
    request_type VARCHAR(10) NOT NULL CHECK (request_type IN ('EDIT', 'DELETE')),
    proposed_data JSONB,
    reason TEXT NOT NULL,
    status VARCHAR(10) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
    admin_comment TEXT,
    resolved_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMP
);

-- idx_courses_not_deleted создаётся в db/migrations.sql после ALTER TABLE courses
CREATE INDEX IF NOT EXISTS idx_email_logs_created ON email_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_email_logs_status ON email_logs(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_course_requests_status ON course_requests(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_course_requests_mentor ON course_requests(mentor_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_course_request_pending
    ON course_requests(course_id, mentor_id, request_type) WHERE status = 'PENDING';


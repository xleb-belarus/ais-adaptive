-- ==============================================================================
-- МИГРАЦИЯ СХЕМЫ: верификация e-mail, OTP-коды, бонусы, лог активности
-- Файл идемпотентен: безопасно выполняется при каждом старте приложения.
-- PostgreSQL 15, чистый SQL (без ORM).
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- 1. Расширение таблицы users
-- ------------------------------------------------------------------------------
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_verified BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS bonus_balance NUMERIC(10,2) NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INT NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP;

-- Существующие учётные записи (демо-данные) считаем подтверждёнными
UPDATE users SET is_verified = TRUE WHERE is_verified IS NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'chk_users_bonus_non_negative'
    ) THEN
        ALTER TABLE users ADD CONSTRAINT chk_users_bonus_non_negative CHECK (bonus_balance >= 0);
    END IF;
END $$;

-- ------------------------------------------------------------------------------
-- 2. Одноразовые коды: подтверждение e-mail и сброс пароля
--    Хранится только HMAC-хеш кода, сам код живёт в письме (TTL 15 минут).
-- ------------------------------------------------------------------------------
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

CREATE INDEX IF NOT EXISTS idx_verif_user_purpose
    ON verification_codes(user_id, purpose, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_verif_expires
    ON verification_codes(expires_at) WHERE used_at IS NULL;

-- ------------------------------------------------------------------------------
-- 3. Бонусные транзакции (кэшбэк, награда за курс, списание, ручная корректировка)
-- ------------------------------------------------------------------------------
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

CREATE INDEX IF NOT EXISTS idx_bonus_student_created
    ON bonus_transactions(student_id, created_at DESC);

-- Награда за 100% прохождение курса начисляется ровно один раз
CREATE UNIQUE INDEX IF NOT EXISTS uq_bonus_course_reward
    ON bonus_transactions(student_id, course_id)
    WHERE reason = 'COURSE_COMPLETION';

-- ------------------------------------------------------------------------------
-- 4. Лог учебной активности (основа GitHub-heatmap и матрицы навыков)
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS activity_logs (
    activity_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    activity_type VARCHAR(30) NOT NULL,
    ref_id BIGINT,
    points SMALLINT NOT NULL DEFAULT 1 CHECK (points > 0),
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_activity_user_created
    ON activity_logs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_activity_created
    ON activity_logs(created_at);

-- ------------------------------------------------------------------------------
-- 5. Идемпотентность импорта вопросов и вариантов ответов
--    Сначала удаляем дубли, накопленные предыдущими перезапусками seed.sql,
--    затем создаём уникальные индексы, на которые опирается ON CONFLICT.
-- ------------------------------------------------------------------------------
DELETE FROM answer_options a
USING answer_options b
WHERE a.question_id = b.question_id
  AND a.option_text = b.option_text
  AND a.option_id > b.option_id;

DELETE FROM questions a
USING questions b
WHERE a.test_id = b.test_id
  AND a.question_text = b.question_text
  AND a.question_id > b.question_id;

CREATE UNIQUE INDEX IF NOT EXISTS uq_questions_test_text
    ON questions(test_id, question_text);
CREATE UNIQUE INDEX IF NOT EXISTS uq_answer_options_question_text
    ON answer_options(question_id, option_text);

-- ------------------------------------------------------------------------------
-- 6. Финансовая детализация заказа: бонусы и фактическая цена позиции
-- ------------------------------------------------------------------------------
ALTER TABLE orders ADD COLUMN IF NOT EXISTS bonus_used_byn NUMERIC(10,2) NOT NULL DEFAULT 0;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS bonus_earned_byn NUMERIC(10,2) NOT NULL DEFAULT 0;

ALTER TABLE order_items ADD COLUMN IF NOT EXISTS discount_byn NUMERIC(10,2) NOT NULL DEFAULT 0;
ALTER TABLE order_items ADD COLUMN IF NOT EXISTS bonus_byn NUMERIC(10,2) NOT NULL DEFAULT 0;
ALTER TABLE order_items ADD COLUMN IF NOT EXISTS price_original NUMERIC(10,2);

-- ------------------------------------------------------------------------------
-- 7. Дополнительные индексы под новые выборки
-- ------------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_orders_status_created ON orders(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_enrollments_status ON student_enrollments(status);


-- ------------------------------------------------------------------------------
-- 9. Ремонт исторических заказов, созданных до исправления бага с ценой позиции.
--    Сумма позиций приводится к orders.total_amount_byn пропорционально,
--    остаток округления относится к последней позиции заказа.
-- ------------------------------------------------------------------------------
WITH bad AS (
    SELECT o.order_id,
           o.total_amount_byn,
           SUM(oi.price_byn) AS items_sum
    FROM orders o
    JOIN order_items oi ON oi.order_id = o.order_id
    GROUP BY o.order_id, o.total_amount_byn
    HAVING SUM(oi.price_byn) <> o.total_amount_byn
      AND SUM(oi.price_byn) > 0
),
calc AS (
    SELECT oi.order_item_id,
           oi.order_id,
           ROW_NUMBER() OVER (PARTITION BY oi.order_id ORDER BY oi.order_item_id DESC) AS rn,
           ROUND(oi.price_byn * b.total_amount_byn / b.items_sum, 2) AS scaled,
           b.total_amount_byn
    FROM order_items oi
    JOIN bad b ON b.order_id = oi.order_id
),
target AS (
    SELECT calc.order_item_id,
           calc.rn,
           calc.total_amount_byn,
           calc.scaled,
           SUM(CASE WHEN calc.rn > 1 THEN calc.scaled ELSE 0 END)
               OVER (PARTITION BY calc.order_id) AS others_sum
    FROM calc
)
UPDATE order_items oi
SET price_byn = CASE WHEN t.rn = 1 THEN t.total_amount_byn - t.others_sum
                     ELSE t.scaled END
FROM target t
WHERE oi.order_item_id = t.order_item_id;

-- ------------------------------------------------------------------------------
-- 8. Представление для быстрой проверки сходимости сумм заказа
--    (используется в чек-листе приёмки: paid_sum должно совпадать с total)
-- ------------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_order_totals AS
SELECT o.order_id,
       o.total_amount_byn,
       COALESCE(SUM(oi.price_byn), 0)::NUMERIC(10,2) AS items_sum_byn,
       (o.total_amount_byn - COALESCE(SUM(oi.price_byn), 0))::NUMERIC(10,2) AS diff_byn
FROM orders o
LEFT JOIN order_items oi ON oi.order_id = o.order_id
GROUP BY o.order_id, o.total_amount_byn;


-- ==============================================================================
-- 10. Контроль доставки писем: журнал email_logs
-- ==============================================================================
CREATE TABLE IF NOT EXISTS email_logs (
    email_log_id BIGSERIAL PRIMARY KEY,
    recipient VARCHAR(190) NOT NULL,
    subject VARCHAR(255) NOT NULL,
    email_type VARCHAR(40) NOT NULL DEFAULT 'GENERAL',
    status VARCHAR(10) NOT NULL CHECK (status IN ('SENT', 'FAILED')),
    error_message TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_email_logs_created ON email_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_email_logs_status ON email_logs(status, created_at DESC);

-- ==============================================================================
-- 11. Мягкое удаление курсов (история заказов и сертификаты не ломаются)
-- ==============================================================================
ALTER TABLE courses ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE courses ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP;
CREATE INDEX IF NOT EXISTS idx_courses_not_deleted ON courses(is_deleted, status);

-- ==============================================================================
-- 12. Заявки менторов на редактирование/удаление курсов
-- ==============================================================================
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

CREATE INDEX IF NOT EXISTS idx_course_requests_status ON course_requests(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_course_requests_mentor ON course_requests(mentor_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_course_request_pending
    ON course_requests(course_id, mentor_id, request_type) WHERE status = 'PENDING';


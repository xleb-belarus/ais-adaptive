"""
Сервис бонусной программы (кэшбэк, награды, списания, ручные корректировки).
Чистый SQL, все изменения баланса — только через журнал bonus_transactions.
"""

import os
from decimal import Decimal, ROUND_HALF_UP

from db.db_manager import execute_query, get_connection, release_connection

CASHBACK_PERCENT = Decimal(os.environ.get('CASHBACK_PERCENT', '5'))
COURSE_COMPLETION_BONUS = Decimal(os.environ.get('COURSE_COMPLETION_BONUS', '10'))
CENT = Decimal('0.01')


def _q(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def get_balance(student_id):
    row = execute_query("SELECT bonus_balance FROM users WHERE user_id = %s;",
                        (student_id,), fetch_one=True)
    return _q(row['bonus_balance']) if row else Decimal('0.00')


def list_transactions(student_id, limit=50):
    rows = execute_query("""
        SELECT bt.bonus_tx_id, bt.amount, bt.reason, bt.balance_after, bt.comment,
               bt.order_id, bt.course_id, bt.created_at,
               c.title AS course_title
        FROM bonus_transactions bt
        LEFT JOIN courses c ON bt.course_id = c.course_id
        WHERE bt.student_id = %s
        ORDER BY bt.created_at DESC, bt.bonus_tx_id DESC
        LIMIT %s;
    """, (student_id, int(limit)), fetch_all=True)
    for r in rows:
        r['amount'] = float(r['amount'])
        r['balance_after'] = float(r['balance_after'])
        r['created_at'] = str(r['created_at'])
    return rows


def apply_transaction(cur, student_id, amount, reason, order_id=None, course_id=None,
                      comment=None):
    """
    Применить бонусную транзакцию внутри УЖЕ открытой транзакции БД.
    cur — обычный psycopg2-курсор (кортежи), блокировка строки users FOR UPDATE.
    Возвращает новый баланс Decimal.
    """
    amount = _q(amount)
    if amount == 0:
        raise ValueError('Сумма бонусной транзакции не может быть нулевой.')

    cur.execute("SELECT bonus_balance FROM users WHERE user_id = %s FOR UPDATE;", (student_id,))
    row = cur.fetchone()
    if row is None:
        raise ValueError('Учётная запись студента не найдена.')
    current = Decimal(str(row[0]))
    new_balance = current + amount
    if new_balance < 0:
        raise ValueError('Недостаточно бонусов на счёте.')

    cur.execute("UPDATE users SET bonus_balance = %s WHERE user_id = %s;",
                (new_balance, student_id))
    cur.execute("""
        INSERT INTO bonus_transactions
            (student_id, order_id, course_id, amount, reason, balance_after, comment)
        VALUES (%s, %s, %s, %s, %s, %s, %s);
    """, (student_id, order_id, course_id, amount, reason, new_balance, comment))
    return new_balance


def award(student_id, amount, reason='ADMIN_ADJUST', order_id=None, course_id=None,
          comment=None):
    """Автономное начисление (вне чужой транзакции)."""
    if reason not in ('CASHBACK', 'COURSE_COMPLETION', 'ADMIN_ADJUST'):
        raise ValueError('Недопустимая причина начисления.')
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            balance = apply_transaction(cur, student_id, amount, reason, order_id,
                                        course_id, comment)
        conn.commit()
        return balance
    except Exception:
        conn.rollback()
        raise
    finally:
        release_connection(conn)


def spend(student_id, amount, order_id=None, comment=None):
    """Списание бонусов (checkout). Возвращает новый баланс."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            balance = apply_transaction(cur, student_id, -_q(amount), 'SPEND', order_id,
                                        None, comment)
        conn.commit()
        return balance
    except Exception:
        conn.rollback()
        raise
    finally:
        release_connection(conn)


def award_course_completion(student_id, course_id):
    """
    Награда за 100% прохождение курса. Идемпотентно: уникальный индекс
    uq_bonus_course_reward не даст начислить бонус дважды за один курс.
    Возвращает начисленную сумму (0.00, если награда уже выдана).
    """
    amount = _q(COURSE_COMPLETION_BONUS)
    if amount <= 0:
        return Decimal('0.00')

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT bonus_balance FROM users WHERE user_id = %s FOR UPDATE;",
                        (student_id,))
            row = cur.fetchone()
            if row is None:
                conn.rollback()
                return Decimal('0.00')
            new_balance = Decimal(str(row[0])) + amount
            cur.execute("""
                INSERT INTO bonus_transactions
                    (student_id, course_id, amount, reason, balance_after, comment)
                VALUES (%s, %s, %s, 'COURSE_COMPLETION', %s, %s)
                ON CONFLICT (student_id, course_id) WHERE reason = 'COURSE_COMPLETION'
                DO NOTHING
                RETURNING bonus_tx_id;
            """, (student_id, course_id, amount, new_balance, 'Награда за завершение курса'))
            if cur.fetchone() is None:
                conn.rollback()
                return Decimal('0.00')
            cur.execute("UPDATE users SET bonus_balance = %s WHERE user_id = %s;",
                        (new_balance, student_id))
        conn.commit()
        return amount
    except Exception:
        conn.rollback()
        raise
    finally:
        release_connection(conn)


def adjust(student_id, amount, comment, admin_id=None):
    """Ручная корректировка баланса администратором."""
    balance = award(student_id, amount, 'ADMIN_ADJUST', comment=comment or 'Ручная корректировка')
    try:
        execute_query(
            "INSERT INTO audit_logs (user_id, action, details) VALUES (%s, 'BONUS_ADJUSTED', %s::jsonb);",
            (admin_id, '{"student_id": %s, "amount": "%s"}' % (int(student_id), _q(amount))),
            commit=True
        )
    except Exception:
        pass
    return balance

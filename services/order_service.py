"""
Сервис оформления заказов и финансовых транзакций на чистом SQL.

Ключевые гарантии:
  * одна транзакция Read Committed на весь checkout;
  * блокировка строки пользователя (bonus_balance) и курсов (цены);
  * пропорциональное распределение промо-скидки и бонусов по позициям;
  * SUM(order_items.price_byn) == orders.total_amount_byn (до копейки);
  * кэшбэк и списание бонусов через журнал bonus_transactions.
"""

import json
from decimal import Decimal, ROUND_HALF_UP, ROUND_DOWN

import psycopg2

from db.db_manager import get_connection, release_connection, execute_query
from services import bonus_service, email_service

CENT = Decimal('0.01')
CASHBACK_PERCENT = Decimal('5')
CURRENCIES = ('BYN', 'RUB', 'USD')


def _money(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _allocate(total, weights):
    """
    Распределить сумму total (Decimal, BYN) пропорционально весам.
    Гарантирует точное равенство суммы долей исходной сумме (остаток — последней позиции).
    """
    if not weights:
        return []
    total_cents = int((_money(total) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    sum_w = sum(weights)
    if sum_w <= 0:
        weights = [Decimal('1')] * len(weights)
        sum_w = Decimal(len(weights))

    result = []
    allocated = 0
    for idx, weight in enumerate(weights):
        if idx == len(weights) - 1:
            cents = total_cents - allocated
        else:
            cents = int((Decimal(total_cents) * weight / sum_w)
                        .to_integral_value(rounding=ROUND_DOWN))
            allocated += cents
        result.append(Decimal(cents) / Decimal(100))
    return result


def checkout_order(student_id, promo_code=None, currency_code='BYN', use_bonus_byn=None):
    """
    Оформить заказ: промокод + бонусы + мультивалютность + чек на e-mail.
    Возвращает словарь с позициями заказа и итоговыми суммами.
    """
    currency_code = (currency_code or 'BYN').upper()
    if currency_code not in CURRENCIES:
        currency_code = 'BYN'

    requested_bonus = Decimal('0.00')
    if use_bonus_byn is not None and str(use_bonus_byn).strip() != '':
        try:
            requested_bonus = max(Decimal(str(use_bonus_byn)), Decimal('0.00'))
        except Exception:
            raise ValueError('Некорректная сумма бонусов к списанию.')
        requested_bonus = _money(requested_bonus)

    conn = get_connection()
    try:
        conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_READ_COMMITTED)
        with conn.cursor() as cur:
            # 0. Блокируем баланс бонусов студента
            cur.execute("SELECT bonus_balance, email, full_name FROM users WHERE user_id = %s FOR UPDATE;",
                        (student_id,))
            user_row = cur.fetchone()
            if not user_row:
                raise ValueError('Учётная запись студента не найдена.')
            bonus_balance = Decimal(str(user_row[0]))
            student_email, student_name = user_row[1], user_row[2]

            # 1. Позиции корзины с блокировкой цен курсов
            cur.execute("""
                SELECT c.course_id, c.title, c.price_byn
                FROM cart_items ci
                JOIN courses c ON ci.course_id = c.course_id
                WHERE ci.student_id = %s AND c.is_deleted = FALSE
                ORDER BY ci.added_at
                FOR UPDATE OF c;
            """, (student_id,))
            items = cur.fetchall()
            if not items:
                raise ValueError('Корзина пуста. Невозможно оформить заказ.')

            weights = [Decimal(str(row[2])) for row in items]
            base_byn = _money(sum(weights))
            if base_byn <= 0:
                raise ValueError('Стоимость позиций заказа должна быть больше нуля.')

            # 2. Промокод
            discount_id, discount_percent, applied_promo = None, 0, None
            if promo_code and str(promo_code).strip():
                cur.execute("""
                    SELECT discount_id, discount_percent, promo_code
                    FROM discounts
                    WHERE promo_code = %s AND is_active = TRUE
                      AND CURRENT_DATE BETWEEN valid_from AND valid_to;
                """, (str(promo_code).strip().upper(),))
                disc = cur.fetchone()
                if not disc:
                    raise ValueError('Промокод не найден или срок его действия истёк.')
                discount_id, discount_percent, applied_promo = disc[0], int(disc[1]), disc[2]

            subtotal_byn = _money(base_byn * (Decimal(100 - discount_percent) / Decimal(100)))

            # 3. Бонусы: не больше баланса и не больше суммы к оплате
            bonus_used = min(requested_bonus, bonus_balance, subtotal_byn)
            bonus_used = _money(bonus_used)
            total_byn = _money(subtotal_byn - bonus_used)

            # 4. Курс валюты
            cur.execute("SELECT exchange_rate_to_byn FROM currencies WHERE currency_code = %s;",
                        (currency_code,))
            rate_row = cur.fetchone()
            rate = Decimal(str(rate_row[0])) if rate_row else Decimal('1.0000')
            total_original = _money(total_byn / rate)

            # 5. Заголовок заказа
            cur.execute("""
                INSERT INTO orders
                    (student_id, discount_id, currency_code, total_amount_original,
                     total_amount_byn, bonus_used_byn, bonus_earned_byn, status)
                VALUES (%s, %s, %s, %s, %s, %s, 0, 'paid')
                RETURNING order_id, created_at;
            """, (student_id, discount_id, currency_code, total_original, total_byn, bonus_used))
            order_id, created_at = cur.fetchone()

            # 6. Позиции заказа: фактическая цена с учётом скидки и бонусов
            after_discount = _allocate(subtotal_byn, weights)
            final_prices = _allocate(total_byn, weights)
            order_items = []
            for (course_id, title, price_byn), share_disc, share_final in zip(items, after_discount, final_prices):
                price_full = _money(price_byn)
                discount_part = _money(price_full - share_disc)
                bonus_part = _money(share_disc - share_final)
                price_original = _money(price_full / rate)
                cur.execute("""
                    INSERT INTO order_items
                        (order_id, course_id, price_byn, price_original, discount_byn, bonus_byn)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (order_id, course_id, share_final, price_original, discount_part, bonus_part))
                order_items.append({
                    'course_id': course_id,
                    'title': title,
                    'price_byn': float(share_final),
                    'price_original': float(price_original),
                    'discount_byn': float(discount_part),
                    'bonus_byn': float(bonus_part),
                })

            # 7. Зачисление на курсы
            cur.execute("""
                INSERT INTO student_enrollments (student_id, course_id, status, completed_modules)
                SELECT %s, course_id, 'assigned', 0 FROM cart_items WHERE student_id = %s
                ON CONFLICT (student_id, course_id) DO NOTHING;
            """, (student_id, student_id))

            # 8. Очистка корзины
            cur.execute("DELETE FROM cart_items WHERE student_id = %s;", (student_id,))

            # 9. Бонусы: списание и кэшбэк
            if bonus_used > 0:
                bonus_service.apply_transaction(
                    cur, student_id, -bonus_used, 'SPEND', order_id=order_id,
                    comment=f'Оплата заказа №{order_id}'
                )
            cashback = _money(total_byn * CASHBACK_PERCENT / Decimal(100))
            if cashback > 0:
                bonus_service.apply_transaction(
                    cur, student_id, cashback, 'CASHBACK', order_id=order_id,
                    comment=f'Кэшбэк {CASHBACK_PERCENT}% по заказу №{order_id}'
                )

            cur.execute("UPDATE orders SET bonus_earned_byn = %s WHERE order_id = %s;",
                        (cashback, order_id))

            # 10. Аудит и учебная активность
            cur.execute("""
                INSERT INTO audit_logs (user_id, action, details)
                VALUES (%s, 'ORDER_PAID', %s::jsonb);
            """, (student_id, json.dumps({
                'order_id': order_id,
                'total_byn': str(total_byn),
                'currency': currency_code,
                'discount_percent': discount_percent,
                'bonus_used_byn': str(bonus_used),
                'bonus_earned_byn': str(cashback),
            }, ensure_ascii=False)))
            cur.execute("""
                INSERT INTO activity_logs (user_id, activity_type, ref_id, points)
                VALUES (%s, 'ORDER_PAID', %s, 2);
            """, (student_id, order_id))

            # 11. Контрольная проверка сходимости сумм внутри транзакции
            cur.execute("SELECT COALESCE(SUM(price_byn), 0) FROM order_items WHERE order_id = %s;",
                        (order_id,))
            items_sum = _money(cur.fetchone()[0])
            if items_sum != total_byn:
                raise RuntimeError(
                    f'Нарушение целостности заказа: сумма позиций {items_sum} != итога {total_byn}')

        conn.commit()

        result = {
            'order_id': order_id,
            'created_at': str(created_at),
            'items': order_items,
            'items_count': len(order_items),
            'currency_code': currency_code,
            'exchange_rate': float(rate),
            'discount_id': discount_id,
            'discount_percent': discount_percent,
            'applied_promo': applied_promo,
            'base_total_byn': float(base_byn),
            'subtotal_byn': float(subtotal_byn),
            'bonus_used_byn': float(bonus_used),
            'bonus_earned_byn': float(cashback),
            'total_amount_byn': float(total_byn),
            'total_amount_original': float(total_original),
            'bonus_balance_after': float(_money(bonus_balance - bonus_used + cashback)),
            'status': 'paid',
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        release_connection(conn)

    # Письмо-чек отправляем ПОСЛЕ успешного commit, ошибки почты не откатывают заказ
    try:
        email_service.notify_order_paid(student_email, {
            'order_id': result['order_id'],
            'items': result['items'],
            'currency_code': result['currency_code'],
            'total_amount_original': result['total_amount_original'],
            'total_amount_byn': result['total_amount_byn'],
            'discount_percent': result['discount_percent'],
            'bonus_used_byn': result['bonus_used_byn'],
            'bonus_earned_byn': result['bonus_earned_byn'],
        })
    except Exception:
        pass

    return result


def get_order_history(student_id, limit=50):
    """История заказов студента с полной расшифровкой скидок, бонусов и позиций."""
    sql = """
        SELECT o.order_id, o.created_at, o.total_amount_original, o.total_amount_byn,
               o.bonus_used_byn, o.bonus_earned_byn, o.currency_code, o.status,
               d.promo_code, d.discount_percent,
               COUNT(oi.order_item_id) AS items_count
        FROM orders o
        LEFT JOIN discounts d ON o.discount_id = d.discount_id
        LEFT JOIN order_items oi ON o.order_id = oi.order_id
        WHERE o.student_id = %s
        GROUP BY o.order_id, o.created_at, o.total_amount_original, o.total_amount_byn,
                 o.bonus_used_byn, o.bonus_earned_byn, o.currency_code, o.status,
                 d.promo_code, d.discount_percent
        ORDER BY o.created_at DESC
        LIMIT %s;
    """
    orders = execute_query(sql, (student_id, int(limit)), fetch_all=True)
    for order in orders:
        items = execute_query("""
            SELECT oi.course_id, c.title, oi.price_byn, oi.price_original,
                   oi.discount_byn, oi.bonus_byn
            FROM order_items oi
            JOIN courses c ON oi.course_id = c.course_id
            WHERE oi.order_id = %s
            ORDER BY oi.order_item_id;
        """, (order['order_id'],), fetch_all=True)
        for item in items:
            for key in ('price_byn', 'price_original', 'discount_byn', 'bonus_byn'):
                if item[key] is not None:
                    item[key] = float(item[key])
        order['items'] = items
        order['created_at'] = str(order['created_at'])
        for key in ('total_amount_original', 'total_amount_byn', 'bonus_used_byn', 'bonus_earned_byn'):
            order[key] = float(order[key] or 0)
    return orders


def get_all_orders(limit=200):
    sql = """
        SELECT o.order_id, o.created_at, o.total_amount_original, o.total_amount_byn,
               o.bonus_used_byn, o.bonus_earned_byn, o.currency_code, o.status,
               u.full_name AS student_name, u.email AS student_email,
               d.promo_code, d.discount_percent,
               COUNT(oi.order_item_id) AS items_count
        FROM orders o
        JOIN users u ON o.student_id = u.user_id
        LEFT JOIN discounts d ON o.discount_id = d.discount_id
        LEFT JOIN order_items oi ON o.order_id = oi.order_id
        GROUP BY o.order_id, o.created_at, o.total_amount_original, o.total_amount_byn,
                 o.bonus_used_byn, o.bonus_earned_byn, o.currency_code, o.status,
                 u.full_name, u.email, d.promo_code, d.discount_percent
        ORDER BY o.created_at DESC
        LIMIT %s;
    """
    rows = execute_query(sql, (int(limit),), fetch_all=True)
    for row in rows:
        row['created_at'] = str(row['created_at'])
        for key in ('total_amount_original', 'total_amount_byn', 'bonus_used_byn', 'bonus_earned_byn'):
            row[key] = float(row[key] or 0)
    return rows

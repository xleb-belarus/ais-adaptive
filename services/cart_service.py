"""
Сервис корзины, промокодов и мультивалютной конвертации на чистом SQL.
Реализует Листинг 3.8 и Листинг 3.9 из курсовой работы.
"""

from decimal import Decimal, ROUND_HALF_UP
from db.db_manager import execute_query

def add_to_cart(student_id, course_id):
    """
    Добавление курса в корзину (Листинг 3.8).
    Конструкция ON CONFLICT DO NOTHING предотвращает дубли.
    """
    available = execute_query(
        "SELECT course_id FROM courses WHERE course_id = %s "
        "AND is_deleted = FALSE AND status = 'active';",
        (course_id,), fetch_one=True
    )
    if not available:
        raise ValueError('Курс недоступен для записи (удалён или снят с публикации).')

    sql = """
        INSERT INTO cart_items (student_id, course_id)
        VALUES (%s, %s)
        ON CONFLICT (student_id, course_id) DO NOTHING
        RETURNING cart_item_id;
    """
    res = execute_query(sql, (student_id, course_id), fetch_one=True, commit=True)
    return res is not None

def remove_from_cart(student_id, course_id):
    sql = "DELETE FROM cart_items WHERE student_id = %s AND course_id = %s RETURNING cart_item_id;"
    res = execute_query(sql, (student_id, course_id), fetch_one=True, commit=True)
    return res is not None

def clear_cart(student_id):
    execute_query("DELETE FROM cart_items WHERE student_id = %s;", (student_id,), commit=True)
    return True

def get_currencies():
    return execute_query("SELECT currency_code, exchange_rate_to_byn, updated_at FROM currencies ORDER BY currency_code;", fetch_all=True)

def update_currency_rate(currency_code, rate):
    sql = "UPDATE currencies SET exchange_rate_to_byn = %s, updated_at = NOW() WHERE currency_code = %s RETURNING currency_code, exchange_rate_to_byn;"
    return execute_query(sql, (rate, currency_code), fetch_one=True, commit=True)

def get_discounts():
    return execute_query("SELECT discount_id, promo_code, discount_percent, valid_from, valid_to, is_active FROM discounts ORDER BY discount_id;", fetch_all=True)

def create_discount(promo_code, discount_percent, valid_from, valid_to):
    sql = """
        INSERT INTO discounts (promo_code, discount_percent, valid_from, valid_to, is_active)
        VALUES (%s, %s, %s, %s, TRUE)
        RETURNING discount_id, promo_code, discount_percent;
    """
    return execute_query(sql, (promo_code.strip().upper(), discount_percent, valid_from, valid_to), fetch_one=True, commit=True)

def get_cart_details(student_id, currency_code='BYN', promo_code=None):
    """
    Получение детального содержимого корзины и расчёт сумм по формуле (2.3).
    """
    currency_code = currency_code.upper() if currency_code else 'BYN'
    if currency_code not in ('BYN', 'RUB', 'USD'):
        currency_code = 'BYN'
        
    items_sql = """
        SELECT ci.cart_item_id, c.course_id, c.title, c.description, c.price_byn, c.modules_count,
               comp.name AS competency_name, lvl.name AS level_name, u.full_name AS mentor_name
        FROM cart_items ci
        JOIN courses c ON ci.course_id = c.course_id
        JOIN competencies comp ON c.competency_id = comp.competency_id
        JOIN levels lvl ON c.level_id = lvl.level_id
        JOIN mentors m ON c.mentor_id = m.user_id
        JOIN users u ON m.user_id = u.user_id
        WHERE ci.student_id = %s AND c.is_deleted = FALSE
        ORDER BY ci.added_at DESC;
    """
    items = execute_query(items_sql, (student_id,), fetch_all=True)
    
    # Расчет базовой суммы в BYN
    base_byn = Decimal('0.00')
    for item in items:
        base_byn += Decimal(str(item['price_byn']))
        
    # Проверка скидки по промокоду
    discount_percent = 0
    discount_id = None
    applied_promo = None
    if promo_code and promo_code.strip():
        disc_sql = """
            SELECT discount_id, promo_code, discount_percent
            FROM discounts
            WHERE promo_code = %s AND is_active = TRUE AND NOW() BETWEEN valid_from AND valid_to;
        """
        disc_row = execute_query(disc_sql, (promo_code.strip().upper(),), fetch_one=True)
        if disc_row:
            discount_id = disc_row['discount_id']
            discount_percent = disc_row['discount_percent']
            applied_promo = disc_row['promo_code']
            
    # Получение обменного курса
    rate_row = execute_query("SELECT exchange_rate_to_byn FROM currencies WHERE currency_code = %s;", 
                             (currency_code,), fetch_one=True)
    rate = Decimal(str(rate_row['exchange_rate_to_byn'])) if rate_row else Decimal('1.0000')
    
    # Формула (2.3): Cost_cur = (Price_BYN * (1 - Disc/100)) / Rate_cur
    multiplier = Decimal(100 - discount_percent) / Decimal(100)
    total_byn = (base_byn * multiplier).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    
    # Пересчет в выбранную валюту:
    # Для USD: total_byn / 3.20
    # Для RUB: total_byn / 0.035
    total_original = (total_byn / rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    
    # Конвертируем цены отдельных элементов для отображения
    for item in items:
        item_byn = Decimal(str(item['price_byn']))
        item['price_original'] = float((item_byn / rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
        item['price_byn'] = float(item_byn)
        
    return {
        'items': items,
        'count': len(items),
        'currency_code': currency_code,
        'exchange_rate': float(rate),
        'discount_id': discount_id,
        'discount_percent': discount_percent,
        'applied_promo': applied_promo,
        'base_total_byn': float(base_byn),
        'total_byn': float(total_byn),
        'total_original': float(total_original)
    }

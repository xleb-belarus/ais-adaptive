"""
Модуль подключения к СУБД PostgreSQL и управление схемой данных.
Реализован на чистом SQL через драйвер psycopg2 без применения ORM-надстроек.
Соответствует требованиям кафедры ИТАС БГУИР.
"""

import os
import sys
import time
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor

# Гарантируем кодировку клиента UTF8
os.environ['PGCLIENTENCODING'] = 'UTF8'

IS_SERVERLESS = bool(os.environ.get('VERCEL') or os.environ.get('AWS_LAMBDA_FUNCTION_NAME'))

# Конфигурация подключения к PostgreSQL:
# 1) Облачная строка подключения (Vercel / Neon / Supabase)
DATABASE_URL = os.environ.get('DATABASE_URL') or os.environ.get('POSTGRES_URL') or ''
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = 'postgresql://' + DATABASE_URL[len('postgres://'):]
if DATABASE_URL and 'sslmode=' not in DATABASE_URL and '127.0.0.1' not in DATABASE_URL and 'localhost' not in DATABASE_URL:
    sep = '&' if '?' in DATABASE_URL else '?'
    DATABASE_URL = f"{DATABASE_URL}{sep}sslmode=require"

# 2) Локальные параметры подключения
DB_HOST = os.environ.get('DB_HOST', '127.0.0.1')
DB_PORT = int(os.environ.get('DB_PORT', 5433))
DB_NAME = os.environ.get('DB_NAME', 'postgres')
DB_USER = os.environ.get('DB_USER', 'postgres')
DB_PASSWORD = os.environ.get('DB_PASSWORD', '')
DB_SSLMODE = os.environ.get('DB_SSLMODE', '')

_connection_pool = None

def reset_pool():
    """Сбросить пул соединений (полезно при обрыве SSL в serverless)."""
    global _connection_pool
    if _connection_pool is not None:
        try:
            _connection_pool.closeall()
        except Exception:
            pass
        _connection_pool = None

def get_pool():
    global _connection_pool
    if _connection_pool is None:
        last_err = None
        attempts = 2 if IS_SERVERLESS else 15
        max_conn = int(os.environ.get('DB_MAX_CONN', 5 if IS_SERVERLESS else 20))
        for attempt in range(attempts):
            try:
                if DATABASE_URL:
                    _connection_pool = pool.SimpleConnectionPool(
                        minconn=1,
                        maxconn=max_conn,
                        dsn=DATABASE_URL,
                        client_encoding='UTF8',
                        connect_timeout=5
                    )
                else:
                    kwargs = dict(
                        minconn=1,
                        maxconn=max_conn,
                        host=DB_HOST,
                        port=DB_PORT,
                        dbname=DB_NAME,
                        user=DB_USER,
                        password=DB_PASSWORD,
                        client_encoding='UTF8',
                        connect_timeout=3
                    )
                    if DB_SSLMODE:
                        kwargs['sslmode'] = DB_SSLMODE
                    _connection_pool = pool.SimpleConnectionPool(**kwargs)
                break
            except Exception as e:
                last_err = e
                time.sleep(0.3 if IS_SERVERLESS else 0.5)
        if _connection_pool is None:
            raise last_err
    return _connection_pool

def get_connection():
    """Получить активное соединение из пула."""
    p = get_pool()
    conn = p.getconn()
    if conn.closed:
        p.putconn(conn, close=True)
        conn = p.getconn()
    conn.autocommit = False
    return conn

def release_connection(conn, close=False):
    """
    Вернуть соединение обратно в пул.

    Перед возвратом обязательно завершаем неявную транзакцию: иначе соединение
    остаётся в состоянии «idle in transaction» и удерживает блокировки таблиц,
    из-за чего миграции и запросы других процессов зависают.
    """
    if _connection_pool and conn:
        if not close and not conn.closed:
            try:
                from psycopg2.extensions import TRANSACTION_STATUS_IDLE
                if conn.get_transaction_status() != TRANSACTION_STATUS_IDLE:
                    conn.rollback()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
        _connection_pool.putconn(conn, close=close)

def execute_query(sql, params=None, fetch_all=False, fetch_one=False, commit=False):
    """
    Выполнение чистого параметризованного SQL-запроса (Prepared Statement).
    Исключает конкатенацию строк и гарантирует защиту от SQL Injection.
    """
    for attempt in range(2):
        conn = get_connection()
        broken = False
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(sql, params or ())
                result = None
                if fetch_all:
                    result = cur.fetchall()
                elif fetch_one:
                    result = cur.fetchone()
                
                if commit:
                    conn.commit()
                return result
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
            broken = True
            try:
                conn.rollback()
            except Exception:
                pass
            if attempt == 0:
                release_connection(conn, close=True)
                reset_pool()
                continue
            raise e
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            raise e
        finally:
            if not broken:
                release_connection(conn)

def execute_script(file_path):
    """Выполнить SQL-скрипт (схему или сиды)."""
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Файл {file_path} не найден.")
    
    with open(file_path, 'r', encoding='utf-8') as f:
        sql = f.read()
    
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        print(f"Скрипт {os.path.basename(file_path)} успешно выполнен.")
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        release_connection(conn)

def initialize_database():
    """Полная идемпотентная инициализация структуры БД и начальных данных.

    Порядок важен: schema.sql создаёт таблицы, migrations.sql доводит уже
    существующую БД до актуальной версии (верификация, бонусы, активность),
    seed.sql наполняет справочники без дублирования строк.
    """
    current_dir = os.path.dirname(os.path.abspath(__file__))
    schema_path = os.path.join(current_dir, 'schema.sql')
    migrations_path = os.path.join(current_dir, 'migrations.sql')
    seed_path = os.path.join(current_dir, 'seed.sql')

    print("Применение схемы DDL (23 таблицы, 3НФ)...")
    execute_script(schema_path)
    print("Применение миграций (верификация e-mail, бонусы, активность)...")
    execute_script(migrations_path)
    print("Сидирование демонстрационных данных (идемпотентно)...")
    execute_script(seed_path)
    print("База данных PostgreSQL готова к работе!")

if __name__ == '__main__':
    initialize_database()

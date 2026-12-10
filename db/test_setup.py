import subprocess, os, time, psycopg2

pg_bin = r'C:\Program Files\PostgreSQL\15\bin'
postgres = os.path.join(pg_bin, 'postgres.exe')
cluster_dir = r'D:\SCDB\senior-fullstack\db_cluster'

pid_file = os.path.join(cluster_dir, 'postmaster.pid')
if os.path.exists(pid_file):
    try:
        os.remove(pid_file)
    except Exception as e:
        print('Could not remove pid file:', e)

log_fp = open(os.path.join(cluster_dir, 'pg_test.log'), 'w')
proc = subprocess.Popen([postgres, '-D', cluster_dir, '-p', '5433'], stdout=log_fp, stderr=log_fp)
time.sleep(2)

print('Postgres PID:', proc.pid)
conn = psycopg2.connect('host=127.0.0.1 port=5433 user=postgres dbname=postgres')
cur = conn.cursor()
cur.execute('SELECT 1 + 1;')
print('RESULT OF SELECT 1 + 1:', cur.fetchone()[0])

schema_file = r'D:\SCDB\senior-fullstack\adaptive_learning_system\db\schema.sql'
with open(schema_file, 'r', encoding='utf-8') as f:
    cur.execute(f.read())
conn.commit()
print('SCHEMA APPLIED!')

seed_file = r'D:\SCDB\senior-fullstack\adaptive_learning_system\db\seed.sql'
with open(seed_file, 'r', encoding='utf-8') as f:
    cur.execute(f.read())
conn.commit()
print('SEED APPLIED!')

cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY table_name;")
tables = [r[0] for r in cur.fetchall()]
print(f'TOTAL TABLES IN DB: {len(tables)}')
for t in tables:
    print('  -', t)

conn.close()
proc.terminate()
proc.wait()
log_fp.close()
print('ALL VERIFIED PERFECTLY!')

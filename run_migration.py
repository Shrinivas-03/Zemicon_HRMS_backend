import psycopg2

password = 'Zemicon@5CR'
sql_file = 'supabase_schema.sql'

with open(sql_file, 'r', encoding='utf-8') as f:
    sql_script = f.read()

print('Connecting to db.otegkeaxbczgdroxtpvx.supabase.co:5432...')
conn = psycopg2.connect(
    host='db.otegkeaxbczgdroxtpvx.supabase.co',
    port=5432,
    user='postgres',
    password=password,
    database='postgres'
)
conn.autocommit = True
cur = conn.cursor()
print('Connected directly to Supabase Postgres!')

cur.execute(sql_script)
print('Migration successfully executed!')

cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';")
tables = [t[0] for t in cur.fetchall()]
print('Public tables in Supabase:', tables)

cur.execute("SELECT name, email, role FROM public.profiles;")
profiles = cur.fetchall()
print('Initial profiles created:', profiles)

cur.close()
conn.close()
print('Done!')


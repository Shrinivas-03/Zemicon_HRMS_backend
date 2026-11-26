import psycopg2

password = 'Zemicon@5CR'
sql_file = 'supabase_all_tables_migration.sql'

with open(sql_file, 'r', encoding='utf-8') as f:
    sql_script = f.read()

print('Connecting to Supabase PostgreSQL...')
conn = psycopg2.connect(
    host='db.otegkeaxbczgdroxtpvx.supabase.co',
    port=5432,
    user='postgres',
    password=password,
    database='postgres'
)
conn.autocommit = True
cur = conn.cursor()
print('Connected successfully!')

print('Executing migration script...')
cur.execute(sql_script)
print('All tables created successfully!')

cur.execute("""
    SELECT table_name 
    FROM information_schema.tables 
    WHERE table_schema = 'public' 
    ORDER BY table_name;
""")
tables = [t[0] for t in cur.fetchall()]
print(f'Total public tables in Supabase ({len(tables)}):')
for t in tables:
    print(f'  - {t}')

cur.close()
conn.close()
print('Migration complete!')

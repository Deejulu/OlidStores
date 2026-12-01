import sqlite3

conn = sqlite3.connect('db.sqlite3')
cursor = conn.cursor()

# Get current columns
cursor.execute('PRAGMA table_info(core_sitecontent)')
cols = set(row[1] for row in cursor.fetchall())

# Add missing columns (removed by migration 0037 but still used by the model)
missing_cols = [
    ('bank_name', 'VARCHAR(100) DEFAULT ""'),
    ('account_name', 'VARCHAR(200) DEFAULT ""'),
    ('account_number', 'VARCHAR(50) DEFAULT ""'),
    ('twitter_handle', 'VARCHAR(100) DEFAULT ""'),
    ('instagram_handle', 'VARCHAR(100) DEFAULT ""'),
    ('facebook_handle', 'VARCHAR(200) DEFAULT ""'),
    ('tiktok_handle', 'VARCHAR(100) DEFAULT ""'),
    ('whatsapp_number', 'VARCHAR(30) DEFAULT ""'),
    ('youtube_handle', 'VARCHAR(200) DEFAULT ""'),
]

for col_name, col_def in missing_cols:
    if col_name not in cols:
        cursor.execute(f'ALTER TABLE core_sitecontent ADD COLUMN {col_name} {col_def}')
        print(f'Added column: {col_name}')
    else:
        print(f'Already exists: {col_name}')

conn.commit()
conn.close()
print('Database columns added successfully')

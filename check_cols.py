import sqlite3
conn = sqlite3.connect('db.sqlite3')
cursor = conn.cursor()
cursor.execute('PRAGMA table_info(core_sitecontent)')
cols = [row[1] for row in cursor.fetchall()]
print('All columns:', cols)
missing = ['background_style', 'bank_name', 'account_name', 'account_number', 'twitter_handle', 'instagram_handle', 'facebook_handle', 'tiktok_handle', 'whatsapp_number', 'youtube_handle', 'background_video']
for m in missing:
    status = "YES" if m in cols else "MISSING"
    print(f'  {m}: {status}')
conn.close()

import sqlite3

c = sqlite3.connect("compete_x.db").cursor()
tables = [t[0] for t in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
print("Tables:", tables)
for t in tables:
    count = c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    print(f"  {t}: {count} rows")
    if count > 0:
        cols = [d[1] for d in c.execute(f"PRAGMA table_info({t})").fetchall()]
        row = c.execute(f"SELECT * FROM {t} LIMIT 1").fetchone()
        print(f"    Cols: {cols}")
        print(f"    Row: {row}")

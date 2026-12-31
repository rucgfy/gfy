from pathlib import Path
import sys
import duckdb
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quantlab.artifacts import PROJECT_ROOT

TABLES = ['calendar', 'members', 'bars', 'security_rules', 'events', 'benchmark', 'fundamentals', 'exposures']
db = PROJECT_ROOT / 'data' / 'database' / 'research.duckdb'
base = PROJECT_ROOT / 'data' / 'processed' / 'synthetic' / 'sim42'
con = duckdb.connect(str(db))
for t in TABLES:
    p = (base / f'{t}.parquet').resolve().as_posix()
    con.execute(f'CREATE OR REPLACE VIEW "{t}" AS SELECT * FROM read_parquet(\'{p}\')')
con.close()
con = duckdb.connect(str(db))
print('bars', con.execute('SELECT count(*) FROM bars').fetchone()[0], 'events', con.execute('SELECT count(*) FROM events').fetchone()[0])
con.close()

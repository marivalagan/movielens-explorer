"""Connection and loading helpers for the dedicated project database."""
from contextlib import closing
import getpass
import json
import os
import re
from pathlib import Path
from .dataset import ROOT, EXPECTED, ratings, validate, write_json

TABLES = ['users', 'movies', 'genres', 'movie_genres', 'ratings']
MARKER = 'DSCI551 MovieLens Explorer v1'


def settings(config=None):
    path = Path(config) if config else ROOT / 'config.local.json'
    if not path.exists():
        path = ROOT / 'config.example.json' if config is None else path
    cfg = json.loads(path.read_text(encoding='utf-8-sig'))
    allowed = {'host', 'port', 'user', 'database'}
    if set(cfg) - allowed:
        raise ValueError('Config accepts only host, port, user, database. Supply password by prompt or MYSQL_PASSWORD.')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', cfg.get('database', '')):
        raise ValueError('Invalid database name; use letters, digits and underscores, starting with a letter.')
    if cfg['database'].lower() in {'mysql', 'sys', 'information_schema', 'performance_schema'}:
        raise ValueError('System databases cannot be used for this project.')
    cfg['port'] = int(cfg.get('port', 3306))
    cfg['password'] = os.environ.get('MYSQL_PASSWORD')
    if cfg['password'] is None:
        cfg['password'] = getpass.getpass(f"MySQL password for {cfg['user']}: ")
    return cfg


def connect(cfg, select_db=True):
    try:
        import mysql.connector
    except ImportError as exc:
        raise RuntimeError('Install requirements: python -m pip install -r requirements.txt') from exc
    args = dict(cfg)
    if not select_db:
        args.pop('database')
    conn = mysql.connector.connect(**args, connection_timeout=15, autocommit=True, charset='utf8mb4')
    with closing(conn.cursor()) as cur:
        cur.execute("SET time_zone = '+00:00'")
        cur.execute('SELECT VERSION()')
        version = cur.fetchone()[0]
        match = re.match(r'^(\d+)\.(\d+)\.(\d+)', version)
        parts = tuple(map(int, match.groups())) if match else ()
        supported = (len(parts) == 3 and
                     (parts[:2] == (8, 4) or
                      (parts[:2] == (8, 0) and parts[2] >= 18)))
        if 'mariadb' in version.lower() or not supported:
            conn.close()
            raise RuntimeError(f'Connected to {version}. Use MySQL 8.0.18+ (8.0 series) or 8.4 LTS.')
        cur.execute("SET SESSION sql_mode = 'ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_DATE,NO_ZERO_IN_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'")
    return conn


def run(conn, sql, parameters=None):
    with closing(conn.cursor()) as cur:
        cur.execute(sql, parameters or {})
        columns = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchall() if cur.description else []
    return columns, rows


def execute(conn, sql):
    return run(conn, sql)


def status(conn, database):
    counts = {table: run(conn, f'SELECT COUNT(*) FROM `{table}`')[1][0][0] for table in TABLES}
    _, rows = run(conn, '''SELECT TABLE_NAME, DATA_LENGTH, INDEX_LENGTH
        FROM information_schema.TABLES WHERE TABLE_SCHEMA=%(database)s
        ORDER BY TABLE_NAME''', {'database': database})
    return {'server_version': run(conn, 'SELECT VERSION()')[1][0][0],
            'counts': counts, 'counts_match_release': counts == EXPECTED,
            'size_estimates_bytes': [{'table': r[0], 'data': r[1], 'indexes': r[2]} for r in rows],
            'size_note': 'InnoDB allocation/statistics estimates, not exact disk file sizes.'}


def ensure_owned(conn, database):
    _, found = run(conn, '''SELECT TABLE_NAME, TABLE_COMMENT FROM information_schema.TABLES
        WHERE TABLE_SCHEMA=%(database)s''', {'database': database})
    if any(name not in TABLES or comment != MARKER for name, comment in found):
        raise ValueError('The database contains unrecognized objects. Use a new dedicated project database.')
    return bool(found)


def load(cfg, archive, rebuild=False):
    # Validate completely before modifying the database; failures are recorded.
    try:
        data, report = validate(archive, ROOT / 'results' / 'data_validation.json')
    except Exception as exc:
        write_json(ROOT / 'results' / 'data_validation.json', {'status': 'failed', 'error': str(exc)})
        raise
    with closing(connect(cfg, select_db=False)) as conn:
        name = cfg['database']  # validated by settings()
        execute(conn, f'CREATE DATABASE IF NOT EXISTS `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci')
        execute(conn, f'USE `{name}`')
        existing = ensure_owned(conn, name)
        if existing and not rebuild:
            raise ValueError('Project tables already exist. Use status, or explicitly load --rebuild to replace them.')
        if existing:
            for table in ['ratings', 'movie_genres', 'genres', 'movies', 'users']:
                execute(conn, f'DROP TABLE IF EXISTS `{table}`')
        sql = (ROOT / 'sql' / 'schema.sql').read_text(encoding='utf-8')
        sql = '\n'.join(line for line in sql.splitlines() if not line.lstrip().startswith('--'))
        # No routines or semicolons inside literals in this simple schema script.
        for statement in sql.split(';'):
            if statement.strip():
                execute(conn, statement)
        conn.autocommit = False
        try:
            with closing(conn.cursor()) as cur:
                for table in ['users', 'movies', 'genres', 'movie_genres']:
                    rows = data[table]
                    marks = ','.join(['%s'] * len(rows[0]))
                    cur.executemany(f'INSERT INTO `{table}` VALUES ({marks})', rows)
                    print(f'Loaded {len(rows):,} {table}', flush=True)
                batch, total = [], 0
                for row in ratings(archive):
                    batch.append(row)
                    if len(batch) == 5000:
                        cur.executemany('INSERT INTO ratings VALUES (%s,%s,%s,%s)', batch)
                        total += len(batch)
                        batch.clear()
                        if total % 100000 == 0:
                            print(f'Loaded {total:,} ratings', flush=True)
                if batch:
                    cur.executemany('INSERT INTO ratings VALUES (%s,%s,%s,%s)', batch)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True
        for table in TABLES:
            execute(conn, f'ANALYZE TABLE `{table}`')
        summary = status(conn, name)
        if not summary['counts_match_release']:
            raise RuntimeError('Post-load row counts do not match the validated release.')
        summary['source_sha256'] = report['archive_sha256']
        write_json(ROOT / 'results' / 'database_status.json', summary)
        return summary

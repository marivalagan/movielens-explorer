"""Local-only browser UI. Reuses the project's SQL, validation and MySQL helpers."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import secrets
import time
from urllib.parse import urlsplit, parse_qs
import webbrowser

from .dataset import ROOT, AGES
from .db import connect, settings, run, status, TABLES
from .queries import QUERIES, DEFAULTS, parameters, sql_for

FIELDS = {
    'q1': ['genre', 'min_year', 'max_year'],
    'q2': ['genre', 'min_ratings', 'top_n'], 'q3': ['user_id'],
    'q4': ['start', 'end'], 'q5': ['start', 'end'], 'q6': ['genre'],
}
ASSETS = {'/': ('index.html', 'text/html; charset=utf-8'),
          '/index.html': ('index.html', 'text/html; charset=utf-8'),
          '/style.css': ('style.css', 'text/css; charset=utf-8'),
          '/main.js': ('main.js', 'text/javascript; charset=utf-8')}


def json_default(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=' ')
    raise TypeError(f'Cannot serialize {type(value).__name__}')


def read_json(path):
    with path.open(encoding='utf-8-sig') as handle:
        return json.load(handle)


class Application:
    def __init__(self, cfg):
        self.cfg = cfg
        self.token = secrets.token_urlsafe(32)

    def bootstrap(self):
        with closing(connect(self.cfg)) as conn:
            summary = status(conn, self.cfg['database'])
            _, genres = run(conn, 'SELECT genre_name FROM genres ORDER BY genre_name')
        return {'database': self.cfg['database'], 'status': summary,
                'genres': [r[0] for r in genres], 'defaults': DEFAULTS,
                'queries': {k: {'title': v[0], 'fields': FIELDS[k], 'sql': sql_for(k)}
                            for k, v in QUERIES.items()},
                'schema_sql': (ROOT / 'sql/schema.sql').read_text(encoding='utf-8'),
                'age_groups': AGES, 'token': self.token}

    def query(self, payload):
        if not isinstance(payload, dict):
            raise ValueError('Expected a query object.')
        query_id = payload.get('query')
        if query_id not in QUERIES:
            raise ValueError('Choose one of the six supported queries.')
        supplied = payload.get('parameters', {})
        if not isinstance(supplied, dict) or set(supplied) - set(FIELDS[query_id]):
            raise ValueError('Unexpected parameters for this query.')
        args = parameters(supplied)
        active = {key: args[key] for key in FIELDS[query_id]}
        sql = sql_for(query_id)
        with closing(connect(self.cfg)) as conn:
            if 'genre' in active:
                _, genres = run(conn, 'SELECT genre_name FROM genres ORDER BY genre_name')
                names = {r[0].casefold(): r[0] for r in genres}
                selected = active['genre'].casefold()
                if selected not in names:
                    raise ValueError('Choose a genre from the list.')
                active['genre'] = names[selected]
            started = time.perf_counter()
            columns, rows = run(conn, sql, active)
            elapsed = (time.perf_counter() - started) * 1000
        return {'query': query_id, 'columns': columns, 'rows': rows,
                'row_count': len(rows), 'elapsed_ms': elapsed, 'parameters': active,
                'sql': sql, 'executed_utc': datetime.now(timezone.utc).isoformat()}

    def sample(self, table):
        if table not in TABLES:
            raise ValueError('Unknown table.')
        order = {'users': 'user_id', 'movies': 'movie_id', 'genres': 'genre_id',
                 'movie_genres': 'movie_id, genre_id', 'ratings': 'user_id, movie_id'}[table]
        with closing(connect(self.cfg)) as conn:
            columns, rows = run(conn, f'SELECT * FROM `{table}` ORDER BY {order} LIMIT 8')
        return {'columns': columns, 'rows': rows}

    def experiments(self):
        groups, warnings = [], []
        for path in sorted((ROOT / 'results').glob('benchmark_*/results.json'), reverse=True):
            try:
                records = read_json(path)
                if not isinstance(records, list) or not records:
                    continue
                environment = read_json(path.parent / 'environment.json')
                cleanup_path = path.parent / 'cleanup.json'
                cleanup = read_json(cleanup_path) if cleanup_path.exists() else {}
                keys = sorted({(r['query'], r['condition']) for r in records})
                for query_id, condition in keys:
                    designs = [r for r in records if (r['query'], r['condition']) == (query_id, condition)]
                    baseline = next((r for r in designs if r['design'] == 'baseline'), None)
                    if baseline is None:
                        continue
                    same = (len({r['result_sha256'] for r in designs}) == 1
                            and len({r['sql'] for r in designs}) == 1
                            and len({json.dumps(r['parameters'], sort_keys=True) for r in designs}) == 1)
                    # Only forward evidence fields needed by the interface.
                    keep = ['design', 'median_ms', 'min_ms', 'max_ms', 'runtime_ms',
                            'row_count', 'result_sha256', 'explain', 'explain_analyze']
                    groups.append({'id': path.parent.name + ':' + query_id + ':' + condition,
                        'folder': path.parent.name, 'query': query_id, 'condition': condition,
                        'sql': baseline['sql'], 'parameters': {k: v for k, v in baseline['parameters'].items()
                                                             if k in FIELDS.get(query_id, [])},
                        'recorded_utc': environment.get('recorded_utc', path.parent.name),
                        'server_version': environment.get('database', {}).get('server_version', 'unknown'),
                        'baseline_restored': cleanup.get('baseline_restored') is True,
                        'matching_results': same,
                        'designs': [{k: r[k] for k in keep} for r in designs]})
            except (OSError, ValueError, KeyError, TypeError) as exc:
                warnings.append(f'Could not read {path.parent.name}: {type(exc).__name__}')
        return {'groups': groups, 'warnings': warnings}

    def reports(self):
        reports = {}
        for filename in ['data_validation.json', 'query_verification.json', 'database_status.json']:
            path = ROOT / 'results' / filename
            if path.exists():
                try:
                    reports[filename] = read_json(path)
                except (OSError, ValueError):
                    reports[filename] = {'status': 'unreadable'}
        return reports


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Never log credentials, request bodies, or query values.
        pass

    def allowed_origin(self):
        hosts = self.server.allowed_hosts
        origin = self.headers.get('Origin')
        return self.headers.get('Host') in hosts and (origin is None or origin in {'http://' + h for h in hosts})

    def send(self, status_code, body, content_type='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body, default=json_default, ensure_ascii=False).encode('utf-8')
        self.send_response(status_code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed_origin():
            return self.send(403, {'error': 'Only the local app origin is allowed.'})
        url = urlsplit(self.path)
        app = self.server.application
        try:
            if url.path in ASSETS:
                filename, mime = ASSETS[url.path]
                return self.send(200, (ROOT / 'web' / filename).read_bytes(), mime)
            if url.path == '/api/bootstrap':
                return self.send(200, app.bootstrap())
            if url.path == '/api/experiments':
                return self.send(200, app.experiments())
            if url.path == '/api/reports':
                return self.send(200, app.reports())
            if url.path == '/api/sample':
                return self.send(200, app.sample(parse_qs(url.query).get('table', [''])[0]))
            return self.send(404, {'error': 'Not found.'})
        except ValueError as exc:
            return self.send(400, {'error': str(exc)})
        except Exception as exc:
            return self.send(500, {'error': f'Could not complete the request: {exc}'})

    def do_POST(self):
        if not self.allowed_origin() or self.headers.get('X-App-Token') != self.server.application.token:
            return self.send(403, {'error': 'Refresh the local page before running a query.'})
        if urlsplit(self.path).path != '/api/query':
            return self.send(404, {'error': 'Not found.'})
        if self.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json':
            return self.send(415, {'error': 'Use JSON input.'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 65536:
                raise ValueError('Request is empty or too large.')
            payload = json.loads(self.rfile.read(length))
            return self.send(200, self.server.application.query(payload))
        except (ValueError, TypeError, KeyError) as exc:
            return self.send(400, {'error': str(exc)})
        except Exception as exc:
            return self.send(500, {'error': f'Query failed: {exc}'})


def main():
    parser = argparse.ArgumentParser(description='MovieLens Explorer — local browser interface')
    parser.add_argument('--port', type=int, default=8501)
    parser.add_argument('--config', help='Existing project connection settings')
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Choose a port from 1024 to 65535.')
    try:
        cfg = settings(args.config)
        with closing(connect(cfg)) as conn:
            run(conn, 'SELECT 1 FROM ratings LIMIT 1')
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
        server.application = Application(cfg)
        server.allowed_hosts = {f'127.0.0.1:{args.port}', f'localhost:{args.port}'}
        url = f'http://127.0.0.1:{args.port}'
        print(f'\nMovieLens Explorer is ready: {url}\nKeep this terminal open. Press Ctrl+C to stop.\n', flush=True)
        if not args.no_browser:
            try:
                webbrowser.open(url)
            except Exception:
                print('Open the address above in your browser.')
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print('\nStopped MovieLens Explorer.')
        finally:
            server.server_close()
    except Exception as exc:
        print(f'Could not start the app: {exc}')
        raise SystemExit(1)


if __name__ == '__main__':
    main()

"""Controlled experiments; collect real plans and timings without assuming wins."""
from datetime import datetime, timezone
import csv
import hashlib
import json
import platform
import statistics
import time
from .dataset import ROOT, write_json
from .db import TABLES, run, execute, ensure_owned, status
from .queries import sql_for, parameters

BASE_INDEXES = {
    'users': {'PRIMARY': ['user_id']},
    'movies': {'PRIMARY': ['movie_id']},
    'genres': {'PRIMARY': ['genre_id'], 'uq_genre_name': ['genre_name']},
    'movie_genres': {'PRIMARY': ['movie_id', 'genre_id'], 'fk_mg_genre': ['genre_id']},
    'ratings': {'PRIMARY': ['user_id', 'movie_id'], 'fk_ratings_movie': ['movie_id']},
}
# New indexes have unique project-owned names. Baseline indexes are never dropped.
DESIGNS = {
    'q4': [('baseline', None, None),
           ('date_index', 'mlx_date', 'rated_at'),
           ('rating_date_index', 'mlx_rating_date', 'rating, rated_at')],
    'q3': [('baseline', None, None),
           ('user_date_index', 'mlx_user_date', 'user_id, rated_at')],
    'q2': [('baseline', None, None),
           ('movie_rating_index', 'mlx_movie_rating', 'movie_id, rating')],
}


def indexes(conn):
    output = {}
    for table in TABLES:
        names, rows = run(conn, f'SHOW INDEX FROM `{table}`')
        output[table] = [dict(zip(names, row)) for row in rows]
    return output


def simplified_indexes(info):
    result = {}
    for table, rows in info.items():
        current = {}
        for row in sorted(rows, key=lambda x: (x['Key_name'], x['Seq_in_index'])):
            current.setdefault(row['Key_name'], []).append(row['Column_name'])
        result[table] = current
    return result


def digest(rows):
    return hashlib.sha256(json.dumps(rows, default=str, separators=(',', ':')).encode()).hexdigest()


def benchmark(conn, database, query_ids=None, repeats=5):
    if repeats < 5:
        raise ValueError('Use at least five measured runs per condition.')
    query_ids = query_ids or ['q4', 'q3', 'q2']
    ensure_owned(conn, database)
    initial = indexes(conn)
    if simplified_indexes(initial) != BASE_INDEXES:
        raise ValueError('Benchmark requires the documented baseline indexes. Rebuild the project database first; no indexes were changed.')
    summary = status(conn, database)
    if not summary['counts_match_release']:
        raise ValueError('Benchmark requires the full verified MovieLens 1M dataset.')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
    folder = ROOT / 'results' / ('benchmark_' + stamp)
    folder.mkdir(parents=True)
    _, variables = run(conn, "SHOW VARIABLES WHERE Variable_name IN ('innodb_buffer_pool_size','sort_buffer_size','optimizer_switch','sql_mode','version_compile_machine','version_compile_os')")
    metadata = {'recorded_utc': stamp, 'client_platform': platform.platform(),
                'python': platform.python_version(), 'database': summary,
                'server_variables': dict(variables), 'initial_indexes': initial,
                'timing_method': 'perf_counter around normal SELECT plus fetchall; warm-up excluded; EXPLAIN ANALYZE collected separately',
                'limitations': 'Single local environment, warm-cache runs, fixed design order; latency includes client/protocol overhead. No cold-cache or concurrency claims.'}
    write_json(folder / 'environment.json', metadata)
    records = []
    try:
        for query_id in query_ids:
            sql = sql_for(query_id)
            conditions = [('default', {})]
            if query_id == 'q4':
                conditions = [('narrow', {'start': '2001-01-01', 'end': '2001-01-08'}),
                              ('broad', {'start': '2000-04-25', 'end': '2003-03-01'})]
            for condition, overrides in conditions:
                args = parameters(overrides)
                baseline_hash = None
                for design, index_name, columns in DESIGNS[query_id]:
                    added = False
                    try:
                        if index_name:
                            execute(conn, f'CREATE INDEX `{index_name}` ON ratings ({columns})')
                            added = True
                        for table in TABLES:
                            execute(conn, f'ANALYZE TABLE `{table}`')
                        # Same query and parameters for each physical design.
                        headers, rows = run(conn, sql, args)
                        result_hash = digest(rows)
                        if baseline_hash is None:
                            baseline_hash = result_hash
                        if result_hash != baseline_hash:
                            raise RuntimeError(f'Query results changed for {query_id}/{condition}/{design}.')
                        durations = []
                        for _ in range(repeats):
                            start = time.perf_counter()
                            _, measured = run(conn, sql, args)
                            durations.append((time.perf_counter() - start) * 1000)
                            if digest(measured) != baseline_hash:
                                raise RuntimeError('Results changed between measured runs.')
                        _, explain = run(conn, 'EXPLAIN FORMAT=TREE ' + sql, args)
                        _, actual = run(conn, 'EXPLAIN ANALYZE ' + sql, args)
                        record = {'query': query_id, 'condition': condition, 'design': design,
                                  'parameters': args, 'sql': sql, 'row_count': len(rows),
                                  'result_sha256': result_hash, 'runtime_ms': durations,
                                  'median_ms': statistics.median(durations),
                                  'min_ms': min(durations), 'max_ms': max(durations),
                                  'explain': [r[0] for r in explain],
                                  'explain_analyze': [r[0] for r in actual],
                                  'indexes': indexes(conn)}
                        filename = f'{query_id}_{condition}_{design}'
                        write_json(folder / (filename + '.json'), record)
                        (folder / (filename + '_plan.txt')).write_text(
                            'SQL\n' + sql + '\n\nPARAMETERS\n' + json.dumps(args, default=str) +
                            '\n\nEXPLAIN\n' + '\n'.join(record['explain']) +
                            '\n\nEXPLAIN ANALYZE\n' + '\n'.join(record['explain_analyze']), encoding='utf-8')
                        records.append(record)
                        print(f'{query_id} / {condition} / {design}: median {record["median_ms"]:.3f} ms; {len(rows)} result rows', flush=True)
                    finally:
                        if added:
                            execute(conn, f'DROP INDEX `{index_name}` ON ratings')
                            execute(conn, 'ANALYZE TABLE ratings')
    finally:
        current = simplified_indexes(indexes(conn))
        write_json(folder / 'cleanup.json', {'baseline_restored': current == BASE_INDEXES,
                                           'indexes': current})
    fields = ['query', 'condition', 'design', 'row_count', 'median_ms', 'min_ms', 'max_ms', 'result_sha256']
    with (folder / 'summary.csv').open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(records)
    write_json(folder / 'results.json', records)
    return folder

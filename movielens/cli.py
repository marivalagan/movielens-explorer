import argparse
from contextlib import closing
import csv
import json
from pathlib import Path
import re
import sys
from .dataset import ROOT, ARCHIVE, AGES, ensure_archive, validate, write_json
from .db import connect, settings, load, run, status
from .queries import QUERIES, DEFAULTS, parameters, sql_for


def display(headers, rows, limit=20, empty_message='No matching records for the selected filters.'):
    if not rows:
        print(empty_message)
        return
    formatted = [[str(v) if v is not None else 'NULL' for v in row] for row in rows[:limit]]
    widths = [min(55, max(len(h), *(len(row[i]) for row in formatted))) for i, h in enumerate(headers)]
    print(' | '.join(h.ljust(w) for h, w in zip(headers, widths)))
    print('-+-'.join('-' * w for w in widths))
    for row in formatted:
        print(' | '.join((value[:w-3] + '...' if len(value) > w else value).ljust(w)
                         for value, w in zip(row, widths)))
    print(f'{len(rows):,} result rows; displaying {min(len(rows), limit):,}.')


def query(conn, query_id, args, output=None, show_sql=False):
    sql = sql_for(query_id)
    # Show and bind only placeholders present in this query's SQL.
    active = {key: args[key] for key in dict.fromkeys(re.findall(r'%\((\w+)\)s', sql))}
    if 'genre' in active:
        _, genre_rows = run(conn, 'SELECT genre_name FROM genres ORDER BY genre_name')
        genres = [row[0] for row in genre_rows]
        canonical = next((name for name in genres
                          if name.casefold() == active['genre'].strip().casefold()), None)
        if canonical is None:
            raise ValueError(f"Unknown genre {active['genre']!r}. Enter a genre name, not a menu number. "
                             + 'Valid genres: ' + ', '.join(genres))
        active['genre'] = canonical
    print('\n' + QUERIES[query_id][0])
    if show_sql:
        print(sql)
        print('Parameters:', json.dumps(active, default=str))
    headers, rows = run(conn, sql, active)
    empty_messages = {
        'q1': 'No movies match that genre and release-year range.',
        'q2': 'No movies in that genre meet the minimum rating count. Try a lower minimum.',
        'q3': 'No ratings found for that user ID.',
        'q4': 'No five-star ratings in that UTC interval. Ratings cover April 2000-February 2003.',
        'q5': 'No ratings in that UTC interval. Ratings cover April 2000-February 2003.',
        'q6': 'No ratings found for that genre.',
    }
    display(headers, rows, empty_message=empty_messages[query_id])
    if query_id == 'q6':
        print('Age-group codes:', '; '.join(f'{k}={v}' for k, v in AGES.items()))
        print('Average is per rating, not an average of user averages.')
    if output:
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            writer.writerows(rows)
        print('Saved full result:', target)
    return headers, rows


def menu(conn):
    fields = {'q1': ['genre', 'min_year', 'max_year'],
              'q2': ['genre', 'min_ratings', 'top_n'], 'q3': ['user_id'],
              'q4': ['start', 'end'], 'q5': ['start', 'end'], 'q6': ['genre']}
    print('MovieLens Explorer | UTC | historical ratings, April 2000-February 2003')
    print('Dates: start is included, end is excluded. Press Enter to use a displayed default.')
    while True:
        print('\n' + '\n'.join(f'{k[1:]}. {v[0]}' for k, v in QUERIES.items()))
        print('g. Show genres\n0. Exit')
        choice = input('Choose: ').strip().lower()
        if choice == '0':
            return
        if choice == 'g':
            display(*run(conn, 'SELECT genre_id, genre_name FROM genres ORDER BY genre_name'))
            continue
        query_id = 'q' + choice
        if query_id not in QUERIES:
            print('Choose 1-6, g, or 0.')
            continue
        try:
            raw = {field: input(f'{field} [{DEFAULTS[field]}]: ').strip() or DEFAULTS[field]
                   for field in fields[query_id]}
            query(conn, query_id, parameters(raw))
        except ValueError as exc:
            print('Invalid input:', exc)


def parser():
    app = argparse.ArgumentParser(description='DSCI 551 MovieLens Explorer (MySQL 8.0 / 8.4)')
    app.add_argument('--config', help='Path to local JSON connection settings, excluding password')
    sub = app.add_subparsers(dest='command', required=True)
    sub.add_parser('fetch', help='Download and fully validate the original dataset; no DB needed')
    load_parser = sub.add_parser('load', help='Create the schema and load the full validated dataset')
    load_parser.add_argument('--rebuild', action='store_true', help='Explicitly replace only recognized project tables in the configured DB')
    sub.add_parser('status', help='Show exact row counts and estimated database size')
    sub.add_parser('menu', help='Interactive query interface')
    sub.add_parser('genres', help='List allowed genre values')
    q = sub.add_parser('query', help='Run one of the six queries')
    q.add_argument('query_id', choices=list(QUERIES))
    for name in DEFAULTS:
        q.add_argument('--' + name.replace('_', '-'), dest=name)
    q.add_argument('--csv', help='Save all returned rows, not just the displayed preview')
    q.add_argument('--show-sql', action='store_true')
    b = sub.add_parser('benchmark', help='Run proposed physical-design experiments and save plans/timings')
    b.add_argument('--query', choices=['q2', 'q3', 'q4'], help='Default: all three experiment queries')
    b.add_argument('--repeats', type=int, default=5)
    sub.add_parser('verify', help='Check six queries against independent calculations from the source')
    return app


def main():
    args = parser().parse_args()
    try:
        if args.command == 'fetch':
            _, report = validate(output=ROOT / 'results' / 'data_validation.json')
            print(json.dumps(report, indent=2))
            return
        cfg = settings(args.config)
        if args.command == 'load':
            print(f"Target: {cfg['host']}:{cfg['port']}/{cfg['database']}")
            summary = load(cfg, ensure_archive(), rebuild=args.rebuild)
            print(json.dumps(summary, indent=2, default=str))
            return
        with closing(connect(cfg)) as conn:
            if args.command == 'status':
                print(json.dumps(status(conn, cfg['database']), indent=2, default=str))
            elif args.command == 'genres':
                display(*run(conn, 'SELECT genre_id, genre_name FROM genres ORDER BY genre_name'))
            elif args.command == 'menu':
                menu(conn)
            elif args.command == 'query':
                query(conn, args.query_id, parameters(vars(args)), args.csv, args.show_sql)
            elif args.command == 'benchmark':
                from .experiments import benchmark
                print('Results:', benchmark(conn, cfg['database'], [args.query] if args.query else None, args.repeats))
            elif args.command == 'verify':
                from .verify import verify
                print(json.dumps(verify(conn, cfg['database']), indent=2, default=str))
    except KeyboardInterrupt:
        print('\nInterrupted. If a benchmark was stopped, inspect cleanup.json before restarting.', file=sys.stderr)
        raise SystemExit(130)
    except Exception as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        raise SystemExit(1)

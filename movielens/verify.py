"""Check MySQL answers against independent Python calculations of source records."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction
from .dataset import ROOT, ARCHIVE, catalog, ensure_archive, ratings, validate, write_json
from .db import run, status
from .queries import sql_for, parameters


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def verify(conn, database):
    data, source_report = validate(ensure_archive())
    summary = status(conn, database)
    require(summary['counts_match_release'], 'Row count mismatch.')
    movies = {mid: (title, year) for mid, title, year in data['movies']}
    ages = dict(data['users'])
    names = {name: gid for gid, name in data['genres']}
    selected_movies = {mid for mid, gid in data['movie_genres'] if gid == names['Comedy']}
    per_movie_sum, per_movie_count = Counter(), Counter()
    per_age_sum, per_age_count = Counter(), Counter()
    per_age_users = defaultdict(set)
    month_counts = Counter()
    history, latest = [], []
    args = parameters()
    start = int(args['start'].replace(tzinfo=timezone.utc).timestamp())
    end = int(args['end'].replace(tzinfo=timezone.utc).timestamp())
    for uid, mid, rating, epoch in ratings(ARCHIVE, converted=False):
        date = datetime.fromtimestamp(epoch, timezone.utc).replace(tzinfo=None)
        if mid in selected_movies:
            per_movie_sum[mid] += rating
            per_movie_count[mid] += 1
            age = ages[uid]
            per_age_sum[age] += rating
            per_age_count[age] += 1
            per_age_users[age].add(uid)
        if uid == 1:
            history.append((mid, movies[mid][0], rating, date))
        if start <= epoch < end:
            month_counts[date.strftime('%Y-%m')] += 1
            if rating == 5:
                latest.append((uid, mid, rating, date))
    checks = []
    outputs = {q: run(conn, sql_for(q), args)[1] for q in ['q1','q2','q3','q4','q5','q6']}
    expected_q1 = [(mid, movies[mid][0], movies[mid][1], 'Comedy') for mid in selected_movies
                   if movies[mid][1] is not None and 1990 <= movies[mid][1] <= 1999]
    expected_q1.sort(key=lambda row: (-row[2], row[0]))
    require(outputs['q1'] == expected_q1, 'Q1 filter/join/order mismatch.')
    checks.append('Q1: exact movie list, genre, release-year filter and ordering')
    ranked = sorted([mid for mid in per_movie_count if per_movie_count[mid] >= 100],
                    key=lambda mid: (-Fraction(per_movie_sum[mid], per_movie_count[mid]), -per_movie_count[mid], mid))[:20]
    require([r[0] for r in outputs['q2']] == ranked, 'Q2 ranking mismatch.')
    for mid, title, mean, count in outputs['q2']:
        require(title == movies[mid][0] and count == per_movie_count[mid], 'Q2 count/title mismatch.')
        require(abs(float(mean) - per_movie_sum[mid] / count) <= 0.000051, 'Q2 average mismatch.')
    checks.append('Q2: minimum count, ranking, counts and means checked independently')
    history.sort(key=lambda r: (r[3], r[0]), reverse=True)
    require(outputs['q3'] == history, 'Q3 history/tie-breaking mismatch.')
    checks.append('Q3: complete user history and deterministic ordering')
    latest.sort(key=lambda r: (r[3], r[0], r[1]), reverse=True)
    require(outputs['q4'] == latest[:50], 'Q4 five-star/date/top-50 mismatch.')
    checks.append('Q4: exact latest-50 records and deterministic timestamp ties')
    require(outputs['q5'] == sorted(month_counts.items()), 'Q5 year-month counts mismatch.')
    checks.append('Q5: exact calendar year-month counts and total')
    require(len(outputs['q6']) == len(per_age_count), 'Q6 age group count mismatch.')
    for age, mean, count, users in outputs['q6']:
        require(count == per_age_count[age] and users == len(per_age_users[age]), 'Q6 count mismatch.')
        require(abs(float(mean) - per_age_sum[age] / count) <= 0.000051, 'Q6 mean mismatch.')
    checks.append('Q6: rating-weighted averages, rating counts and distinct users')
    # Check the boundary convention using a timestamp that actually exists.
    _, edge = run(conn, 'SELECT MIN(rated_at) FROM ratings')
    first = edge[0][0]
    _, at_start = run(conn, 'SELECT COUNT(*) FROM ratings WHERE rated_at >= %(t)s AND rated_at <= %(t)s', {'t': first})
    _, excluded = run(conn, 'SELECT COUNT(*) FROM ratings WHERE rated_at >= %(t)s AND rated_at < %(t)s', {'t': first})
    require(at_start[0][0] > 0 and excluded[0][0] == 0, 'UTC interval boundary mismatch.')
    checks.append('UTC half-open interval boundary sanity check')
    # Verify constraints on a real connection without leaving test data behind.
    conn.autocommit = False
    try:
        import mysql.connector
        rejected = []
        run(conn, 'INSERT INTO users VALUES (999998,25)')
        for label, statement, expected_errno in [
            ('rating range', 'INSERT INTO ratings VALUES (999998,1,6,\'2001-01-01\')', 3819),
            ('foreign key', 'INSERT INTO ratings VALUES (999999,1,3,\'2001-01-01\')', 1452),
            ('age group', 'INSERT INTO users VALUES (999999,99)', 3819)]:
            try:
                run(conn, statement)
            except mysql.connector.DatabaseError as exc:
                if exc.errno == expected_errno:
                    rejected.append(label)
                else:
                    raise
        require(len(rejected) == 3, 'A database constraint accepted invalid data.')
        checks.append('MySQL rejects invalid rating, unknown user, and invalid age group')
    finally:
        conn.rollback()
        conn.autocommit = True
    report = {'status': 'passed', 'server_version': summary['server_version'],
              'source_sha256': source_report['archive_sha256'],
              'query_result_counts': {q: len(rows) for q, rows in outputs.items()},
              'checks': checks}
    write_json(ROOT / 'results' / 'query_verification.json', report)
    return report

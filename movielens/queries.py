"""Readable query definitions and parameter validation; SQL stays in sql/."""
from datetime import datetime
from pathlib import Path
from .dataset import ROOT

QUERIES = {
    'q1': ('Movie search by genre and release year', 'q1_movie_search.sql'),
    'q2': ('Top movies in a genre with a minimum rating count', 'q2_genre_ranking.sql'),
    'q3': ('A user\'s rating history, newest first', 'q3_user_history.sql'),
    'q4': ('Up to 50 recent five-star ratings in a UTC interval', 'q4_recent_five_star.sql'),
    'q5': ('Rating activity by calendar year-month', 'q5_monthly_activity.sql'),
    'q6': ('Rating-weighted averages by age group within one genre', 'q6_age_group_ratings.sql'),
}
DEFAULTS = {'genre': 'Comedy', 'min_year': 1990, 'max_year': 1999,
            'min_ratings': 100, 'top_n': 20, 'user_id': 1,
            'start': '2001-01-01', 'end': '2002-01-01'}


def sql_for(query_id):
    text = (ROOT / 'sql' / QUERIES[query_id][1]).read_text(encoding='utf-8')
    return '\n'.join(line for line in text.splitlines() if not line.lstrip().startswith('--')).strip().rstrip(';')


def parameters(overrides=None):
    values = DEFAULTS | {k: v for k, v in (overrides or {}).items() if v is not None and k in DEFAULTS}
    values['genre'] = values['genre'].strip()
    if not values['genre']:
        raise ValueError('Genre must not be empty.')
    for key in ['min_year', 'max_year', 'min_ratings', 'top_n', 'user_id']:
        values[key] = int(values[key])
    if not 1 <= values['min_year'] <= values['max_year'] <= 9999:
        raise ValueError('Release-year range must be ordered and within 1..9999.')
    if values['min_ratings'] < 1 or values['user_id'] < 1 or not 1 <= values['top_n'] <= 1000:
        raise ValueError('Positive user/minimum count required; top_n must be 1..1000.')
    try:
        for key in ['start', 'end']:
            values[key] = datetime.strptime(str(values[key]), '%Y-%m-%d')
    except ValueError as exc:
        raise ValueError('Dates must be real calendar dates in YYYY-MM-DD format.') from exc
    if values['start'] >= values['end']:
        raise ValueError('The exclusive end date must be after the start date.')
    return values

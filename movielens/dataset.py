"""Download and validate the original archive; never distribute its raw records."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'data' / 'ml-1m.zip'
SOURCE = 'https://files.grouplens.org/datasets/movielens/ml-1m.zip'
# Fingerprint of the verified stable archive, not a publisher digital signature.
SHA256 = 'a6898adb50b9ca05aa231689da44c217cb524e7ebd39d264c56e2832f2c54e20'
EXPECTED = {'users': 6040, 'movies': 3883, 'genres': 18,
            'movie_genres': 6408, 'ratings': 1000209}
AGES = {1: 'Under 18', 18: '18-24', 25: '25-34', 35: '35-44',
        45: '45-49', 50: '50-55', 56: '56+'}


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=str) + '\n', encoding='utf-8')


def ensure_archive(path=ARCHIVE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        print('Downloading the original MovieLens 1M archive from GroupLens...', flush=True)
        temporary = path.with_suffix('.download')
        try:
            with urllib.request.urlopen(SOURCE, timeout=60) as response, temporary.open('wb') as output:
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > 20_000_000:
                        raise ValueError('Unexpected archive size; download stopped.')
                    output.write(chunk)
            if hashlib.sha256(temporary.read_bytes()).hexdigest() != SHA256:
                raise ValueError('Downloaded archive fingerprint differs from the verified release.')
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != SHA256:
        raise ValueError(f'Archive fingerprint mismatch at {path}. Do not load this file.')
    return path


def source_lines(archive, filename):
    # Read only known members, without extracting arbitrary archive paths.
    with zipfile.ZipFile(archive) as z:
        info = z.getinfo('ml-1m/' + filename)
        if info.file_size > 60_000_000:
            raise ValueError('Unexpected source member size.')
        with z.open(info) as raw, io.TextIOWrapper(raw, encoding='latin-1') as text:
            for number, line in enumerate(text, 1):
                yield number, line.rstrip('\r\n').split('::')


def catalog(archive):
    users, movies, links = [], [], []
    genre_names = set()
    genre_lists = {}
    for number, row in source_lines(archive, 'users.dat'):
        if len(row) != 5:
            raise ValueError(f'users.dat line {number}: expected 5 fields.')
        users.append((int(row[0]), int(row[2])))
    for number, row in source_lines(archive, 'movies.dat'):
        if len(row) != 3:
            raise ValueError(f'movies.dat line {number}: expected 3 fields.')
        movie_id, title, genres = int(row[0]), row[1], row[2].split('|')
        match = re.search(r'\((\d{4})\)$', title)
        movies.append((movie_id, title, int(match[1]) if match else None))
        genre_lists[movie_id] = genres
        genre_names.update(genres)
    genres = [(i, name) for i, name in enumerate(sorted(genre_names), 1)]
    ids = {name: i for i, name in genres}
    for movie_id, names in genre_lists.items():
        links.extend((movie_id, ids[name]) for name in names)
    return {'users': users, 'movies': movies, 'genres': genres, 'movie_genres': links}


def ratings(archive, converted=True):
    for number, row in source_lines(archive, 'ratings.dat'):
        if len(row) != 4:
            raise ValueError(f'ratings.dat line {number}: expected 4 fields.')
        user_id, movie_id, rating, epoch = map(int, row)
        timestamp = datetime.fromtimestamp(epoch, timezone.utc).replace(tzinfo=None) if converted else epoch
        yield user_id, movie_id, rating, timestamp


def validate(archive=ARCHIVE, output=None):
    archive = ensure_archive(archive)
    data = catalog(archive)
    user_ids = {x[0] for x in data['users']}
    movie_ids = {x[0] for x in data['movies']}
    if len(user_ids) != len(data['users']) or len(movie_ids) != len(data['movies']):
        raise ValueError('Duplicate catalog primary key.')
    if any(age not in AGES or uid < 1 for uid, age in data['users']):
        raise ValueError('Invalid user ID or age-group code.')
    if any(not title or len(title) > 255 or mid < 1 for mid, title, _ in data['movies']):
        raise ValueError('Invalid movie ID or title.')
    if any(not name or len(name) > 32 for _, name in data['genres']):
        raise ValueError('Invalid genre name.')
    if len(set(data['movie_genres'])) != len(data['movie_genres']):
        raise ValueError('Duplicate genre membership.')
    seen, distribution = set(), Counter()
    earliest, latest, count = None, None, 0
    for user, movie, rating, epoch in ratings(archive, converted=False):
        if user not in user_ids or movie not in movie_ids:
            raise ValueError(f'Unknown reference in rating ({user}, {movie}).')
        if not 1 <= rating <= 5:
            raise ValueError(f'Invalid rating ({user}, {movie}): {rating}.')
        if (user, movie) in seen:
            raise ValueError(f'Duplicate rating pair: ({user}, {movie}).')
        seen.add((user, movie))
        distribution[rating] += 1
        earliest = epoch if earliest is None else min(earliest, epoch)
        latest = epoch if latest is None else max(latest, epoch)
        count += 1
    counts = {name: len(rows) for name, rows in data.items()}
    counts['ratings'] = count
    if counts != EXPECTED:
        raise ValueError(f'Unexpected stable-release row counts: {counts}.')
    report = {'status': 'passed', 'source': SOURCE, 'archive_sha256': SHA256,
              'counts': counts, 'rating_distribution': dict(sorted(distribution.items())),
              'earliest_rating_utc': datetime.fromtimestamp(earliest, timezone.utc).isoformat(),
              'latest_rating_utc': datetime.fromtimestamp(latest, timezone.utc).isoformat(),
              'missing_release_years': sum(m[2] is None for m in data['movies']),
              'max_title_length': max(len(m[1]) for m in data['movies']),
              'unique_rating_pairs': True, 'valid_references': True}
    if output:
        write_json(output, report)
    return data, report

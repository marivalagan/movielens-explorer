# Data model and query workload

## Problem and scope

A viewer choosing a Comedy film needs a ranked list supported by enough ratings to avoid treating a single high score as strong evidence. Q2 makes the minimum count explicit. A viewer or analyst inspecting prior activity needs a complete, chronologically ordered history with movie titles; Q3 joins the rating records to the catalog. Q1 narrows catalog discovery by genre and release year. Q4, Q5 and Q6 support inspection of recent high ratings, changes in activity and age-group participation within this historical dataset.

The implementation is an individual MySQL project. NoSQL is outside its scope. The application provides descriptive retrieval and aggregates, not collaborative filtering or an unseen-film recommendation feature. A minimum count is a practical filter, not a statistical confidence guarantee.

## Acquisition and transformation

`movielens/dataset.py` downloads the fixed GroupLens MovieLens 1M ZIP over HTTPS and checks SHA-256:

```text
a6898adb50b9ca05aa231689da44c217cb524e7ebd39d264c56e2832f2c54e20
```

This recorded fingerprint detects a changed archive; it is not a publisher digital signature. Files are read directly from the ZIP, using Latin-1 and double-colon delimiters.

| Source | Fields retained | Transformation |
|---|---|---|
| `users.dat` | UserID, Age | Preserve user ID and age-group code; omit gender, occupation and ZIP code because the workload does not use them |
| `movies.dat` | MovieID, Title, Genres | Preserve title; extract the final parenthesized four-digit year; split pipe-separated genres into memberships |
| `ratings.dat` | UserID, MovieID, Rating, Timestamp | Preserve rating and identifiers; convert epoch seconds into UTC DATETIME |

Genre names are sorted before assigning IDs, producing stable IDs for this source archive. Source movie IDs are preserved, including gaps. A title retains its original year suffix while the separate numeric `release_year` supports range filtering. Unparseable years would be NULL; the validated release contains zero missing years. Maximum observed title length is 82 characters, within the 255-character schema limit.

The loader validates the archive before changing tables: expected counts, catalog primary-key uniqueness, unique user/movie rating pairs, genre memberships, user/movie references, allowed age codes, rating range and field lengths. Users, movies and genres load before membership and rating rows. Ratings are inserted in batches of 5,000. Data inserts commit as one transaction; MySQL schema DDL commits separately. If data insertion fails, the inserted data rolls back while created tables remain. An explicit rebuild is needed to retry that incomplete schema.

The connection sets UTC and strict SQL mode, including `ONLY_FULL_GROUP_BY`. Stored DATETIME values are timezone-naive UTC by convention. The source contains 1,000,209 ratings from 2000-04-25T23:05:32+00:00 through 2003-02-28T17:49:50+00:00. Age codes describe groups, not exact ages: 1=under 18; 18=18-24; 25=25-34; 35=35-44; 45=45-49; 50=50-55; 56=56+.

## ER model

```mermaid
erDiagram
    users ||--o{ ratings : submits
    movies ||--o{ ratings : receives
    movies ||--o{ movie_genres : has
    genres ||--o{ movie_genres : classifies
    users {
        INT user_id PK
        TINYINT age_group_code
    }
    movies {
        INT movie_id PK
        VARCHAR title
        SMALLINT release_year
    }
    genres {
        SMALLINT genre_id PK
        VARCHAR genre_name UK
    }
    ratings {
        INT user_id PK,FK
        INT movie_id PK,FK
        TINYINT rating
        DATETIME rated_at
    }
    movie_genres {
        INT movie_id PK,FK
        SMALLINT genre_id PK,FK
    }
```

Each rating has exactly one user and movie; the composite key permits at most one rating per user/movie pair. Each membership has exactly one movie and genre. The schema permits catalog records with no related ratings or memberships, even though the source has stronger participation properties. Movies and genres form a many-to-many relationship; users and movies form another through ratings.

## Schema decisions

The executable definition is [schema.sql](../sql/schema.sql).

| Table | Primary key | Other constraints / baseline indexes |
|---|---|---|
| users | `user_id` | CHECK restricts age-group code to the seven source codes |
| movies | `movie_id` | Required title; nullable SMALLINT release year |
| genres | `genre_id` | UNIQUE genre name |
| movie_genres | `(movie_id, genre_id)` | Foreign keys to both catalogs; secondary index on genre_id |
| ratings | `(user_id, movie_id)` | Foreign keys to users and movies; CHECK rating 1-5; secondary index on movie_id |

InnoDB's primary key is clustered. Secondary indexes carry the primary-key columns, which matters for covering access and implicit ordering in the experiments. The two junction-style primary keys prevent duplicate relationships. Selecting one genre therefore avoids multiplying a film's ratings through multiple memberships. Genre text belongs in one catalog rather than being repeated on every rating.

The `ratings` primary key begins with user_id, making user-specific lookups possible without an added workload index. The movie_id secondary index supports the movie foreign key and movie-based joins. These integrity indexes are retained in every experiment; “baseline” does not mean no indexes.

The saved [database status](../results/database_status.json) reports 89,391,104 bytes of data allocation plus 25,903,104 bytes of index allocation: 115,294,208 bytes, or 109.953 MiB. Allocation/statistics estimates vary with storage state and are not exact file sizes. The current schema has no persistent summary tables or workload candidate indexes.

## Workload SQL and semantics

Values are bound using Connector/Python rather than interpolated into SQL. Genre input is checked against the catalog. Positive IDs/counts, ordered year ranges, valid calendar dates and a top-N bound of 1-1000 are checked in Python. Primary keys, foreign keys and CHECK constraints independently protect stored data.

### Q1: Search by genre and release year

**Application question:** Which films in a selected genre fall within an inclusive release-year range?

```sql
-- One selected genre, inclusive release-year range. Each movie occurs once.
SELECT m.movie_id, m.title, m.release_year, g.genre_name
FROM movies AS m
JOIN movie_genres AS mg ON mg.movie_id = m.movie_id
JOIN genres AS g ON g.genre_id = mg.genre_id
WHERE g.genre_name = %(genre)s
  AND m.release_year BETWEEN %(min_year)s AND %(max_year)s
ORDER BY m.release_year DESC, m.movie_id ASC;
```

Defaults: Comedy, 1990-1999. The genre lookup and two joins identify qualifying films; BETWEEN includes both year endpoints. Results sort by release year descending, then movie ID ascending. Default verification returns 743 rows.

### Q2: Genre rankings with a minimum rating count

**Application question:** Which films in a genre have the highest average rating after requiring enough ratings to support the ranking?

```sql
-- Count all ratings per qualifying movie, not just five-star ratings.
SELECT m.movie_id, m.title, AVG(r.rating) AS average_rating,
       COUNT(*) AS rating_count
FROM movies AS m
JOIN movie_genres AS mg ON mg.movie_id = m.movie_id
JOIN genres AS g ON g.genre_id = mg.genre_id
JOIN ratings AS r ON r.movie_id = m.movie_id
WHERE g.genre_name = %(genre)s
GROUP BY m.movie_id, m.title
HAVING COUNT(*) >= %(min_ratings)s
ORDER BY average_rating DESC, rating_count DESC, m.movie_id ASC
LIMIT %(top_n)s;
```

Defaults: Comedy, at least 100 ratings, top 20. The four-table join includes all ratings for films in the selected genre. GROUP BY computes one mean and count per film; HAVING removes films below the count threshold. Ordering uses the unrounded database mean, count descending, then movie ID ascending. The displayed four-decimal mean is presentation formatting. The minimum count is not a date or five-star filter.

### Q3: Viewer history

**Application question:** What has a particular viewer rated most recently?

```sql
SELECT m.movie_id, m.title, r.rating, r.rated_at
FROM ratings AS r
JOIN movies AS m ON m.movie_id = r.movie_id
WHERE r.user_id = %(user_id)s
ORDER BY r.rated_at DESC, r.movie_id DESC;
```

Default: user 1, whose verification result has 53 rows. The user selection narrows ratings, the movie join supplies titles, and ORDER BY returns newest first. Equal timestamps are resolved by movie ID descending. The query returns the complete history for that user.

### Q4: Latest five-star activity

**Application question:** Which up to 50 five-star rating records occurred most recently within a chosen UTC interval?

```sql
-- Half-open UTC date interval. Stable tie-breaking matters for LIMIT.
SELECT r.user_id, r.movie_id, r.rating, r.rated_at
FROM ratings AS r
WHERE r.rating = 5
  AND r.rated_at >= %(start)s AND r.rated_at < %(end)s
ORDER BY r.rated_at DESC, r.user_id DESC, r.movie_id DESC
LIMIT 50;
```

The interval includes start midnight and excludes end midnight. Ties are resolved by user ID descending, then movie ID descending. LIMIT applies after ordering. The selected records are rating events; different viewers can rate the same film. The CLI default is calendar year 2001; the GUI initially uses January 1-8, 2001. The experiment compares that week with April 25, 2000 through before March 1, 2003.

### Q5: Monthly activity

**Application question:** How many ratings were recorded in each calendar year-month of the selected interval?

```sql
-- Keep the WHERE predicate on the raw date column so a date index is usable.
-- Group by year AND month, never month number alone. Only active months appear.
SELECT DATE_FORMAT(r.rated_at, '%Y-%m') AS rating_month,
       COUNT(*) AS rating_count
FROM ratings AS r
WHERE r.rated_at >= %(start)s AND r.rated_at < %(end)s
GROUP BY DATE_FORMAT(r.rated_at, '%Y-%m')
ORDER BY rating_month ASC;
```

Default: calendar year 2001, producing 12 active months. The WHERE condition uses the raw timestamp column, while DATE_FORMAT is used for grouping. Grouping by year and month avoids combining different years. Months with zero ratings are omitted; this is not a complete calendar table.

### Q6: Age-group comparison within a genre

**Application question:** How do mean ratings and participation differ between age groups for a selected genre?

```sql
-- Rating-weighted mean: each qualifying rating has one vote.
-- Exactly one genre is selected; the junction PK prevents duplicate memberships.
SELECT u.age_group_code, AVG(r.rating) AS average_rating,
       COUNT(*) AS rating_count, COUNT(DISTINCT r.user_id) AS user_count
FROM users AS u
JOIN ratings AS r ON r.user_id = u.user_id
JOIN movie_genres AS mg ON mg.movie_id = r.movie_id
JOIN genres AS g ON g.genre_id = mg.genre_id
WHERE g.genre_name = %(genre)s
GROUP BY u.age_group_code
ORDER BY u.age_group_code ASC;
```

Default: Comedy, producing seven groups. Each individual rating has one vote in AVG, so prolific raters contribute more. COUNT(*) reports ratings; COUNT(DISTINCT user_id) reports participating users. This is not the mean of per-user means, a causal comparison, or an inference about the general population.

## Scope and limitations

The data reflects a historical, self-selected MovieLens population. Demographics were voluntarily supplied and not verified by the source. Multi-genre films can appear in different genre searches, but are not duplicated inside a single-genre result. The source contains one retained rating per user/movie pair, so the database does not represent every possible revision of a user's rating. Filtering and ranking support inspection of this dataset, not a claim about current audience preferences.

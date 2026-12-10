# Physical design and measured query processing

## Recorded environment and reproducibility

The included runs were recorded on November 12, 2026 UTC using MySQL 8.0.46, Python 3.13.15 and Windows 11. Each run's `environment.json` retains server variables, table sizes and initial index metadata. No new database benchmark is implied by repackaging these records.

| Experiment | Saved evidence folder |
|---|---|
| Q4, narrow and broad dates | [20261112T014635_402994Z](../results/benchmark_20261112T014635_402994Z/) |
| Q3, user 1 | [20261112T014934_270645Z](../results/benchmark_20261112T014934_270645Z/) |
| Q2, Comedy | [20261112T015015_729007Z](../results/benchmark_20261112T015015_729007Z/) |

In each folder, `results.json` is the canonical record containing SQL, parameters, raw durations, median/minimum/maximum, result count/hash, EXPLAIN trees, EXPLAIN ANALYZE trees and index metadata for every design. `cleanup.json` confirms the restored baseline. The browser reads these three files directly; individual duplicate JSON, text-plan and CSV exports are not required in the repository.

Run `python run.py benchmark --query q4` with the project environment's Python to reproduce Q4; omit `--query q4` to run Q4, Q3 and Q2. Do not run other app queries or data writes concurrently. The benchmark requires the full dataset, recognized project tables and exactly the documented baseline indexes.

## Method

1. Confirm baseline index definitions and source row counts.
2. For each query/condition, test baseline, then one candidate index at a time. Refresh optimizer statistics using ANALYZE TABLE.
3. Execute a warm-up SELECT and hash its complete, ordered result. Require the same hash across designs within the condition.
4. Measure five normal SELECT-plus-fetchall calls using perf_counter. Check each measured answer against the baseline hash; report the median and range.
5. Collect EXPLAIN FORMAT=TREE and EXPLAIN ANALYZE separately from normal-query timing.
6. Drop each added candidate and refresh rating-table statistics. Record the final index definitions and whether the baseline was restored.

The three saved runs contain ten design/condition records, each with five measured durations. All within-condition result hashes agree, and each cleanup record reports `baseline_restored: true`. Timing includes connector/protocol and result-fetch overhead, excludes index construction and statistics refresh, and excludes the warm-up. EXPLAIN ANALYZE timings are instrumented measurements, not the table's normal-query medians. Optimizer cost units are not milliseconds.

## Index alternatives

All candidates apply to `ratings`; primary, unique and foreign-key-supporting baseline indexes remain present.

| Workload | Added candidate | Purpose |
|---|---|---|
| Q4 | `mlx_date (rated_at)` | Date-range access and timestamp ordering |
| Q4 | `mlx_rating_date (rating, rated_at)` | Equality on rating, then date range and order; covers the requested rating fields through InnoDB primary-key suffixes |
| Q3 | `mlx_user_date (user_id, rated_at)` | User equality followed by history order |
| Q2 | `mlx_movie_rating (movie_id, rating)` | Movie-based lookup that supplies rating values directly |

The benchmark creates and drops these indexes; the final baseline database does not retain them. Reversing the Q4 key to `(rated_at, rating)` was not measured: it would place the range key first, so it must not be presented as an experimentally tested alternative. No extra `(genre_id, movie_id)` membership index is needed for these experiments because the existing genre_id secondary index already carries the junction primary-key columns.

## Results

| Query | Condition | Design | Median ms | Min-max ms | Result rows |
|---|---|---|---:|---:|---:|
| Q4 | narrow | `baseline` | 507.258 | 474.391-577.123 | 50 |
| Q4 | narrow | `date_index` | 2.854 | 2.492-5.228 | 50 |
| Q4 | narrow | `rating_date_index` | 0.636 | 0.584-0.683 | 50 |
| Q4 | broad | `baseline` | 610.951 | 486.552-774.606 | 50 |
| Q4 | broad | `date_index` | 71.851 | 66.227-73.787 | 50 |
| Q4 | broad | `rating_date_index` | 2.233 | 1.894-2.682 | 50 |
| Q3 | default | `baseline` | 0.772 | 0.700-1.021 | 53 |
| Q3 | default | `user_date_index` | 0.819 | 0.717-1.125 | 53 |
| Q2 | default | `baseline` | 6,546.214 | 6,297.981-6,668.925 | 20 |
| Q2 | default | `movie_rating_index` | 4,831.242 | 4,532.654-5,238.729 | 20 |

## Q4: selective access, ordering and early stopping

**Question:** What are the latest 50 five-star ratings within a specified historical UTC interval?

The narrow condition is `[2001-01-01, 2001-01-08)`; the broad condition is `[2000-04-25, 2003-03-01)`. The baseline plan scans the full ratings table (approximately one million rows in the displayed plan), filters qualifying five-star ratings, sorts them and returns 50. It processes 1,110 qualifying records in the narrow interval and 226,310 in the broad interval. Relative to 1,000,209 ratings, these are approximately 0.111% and 22.626% selectivity for the combined predicates.

With the date-only index, MySQL scans backward through the date range and filters rating=5, stopping when it has 50 matches. The plans show 244 scanned entries for the narrow condition and 326 for the broad one. The index does not itself contain rating, so access is not covering for this query.

With `(rating, rated_at)`, the fixed rating value selects a five-star range, then the date bounds restrict it. InnoDB's secondary entries also carry the `(user_id, movie_id)` primary key. Within rating=5, a reverse scan can therefore supply the full timestamp/user/movie descending order and all selected fields. Both recorded composite plans return 50 entries without an explicit sort. This explains why a broad interval can remain efficient: the engine can stop early instead of processing every qualifying rating.

The normal-query median decreases from 507.258 to 0.636 ms for the narrow case (about 797.32 times baseline/candidate) and from 610.951 to 2.233 ms for the broad case (about 273.60 times). These ratios describe these measurements only. The broad date-only case is slower than the narrow case despite similar entry counts; the plans alone do not isolate cache locality, clustered lookups, scheduling and other runtime effects.

Narrow baseline, recorded EXPLAIN ANALYZE:

```text
-> Limit: 50 row(s)  (cost=94478 rows=50) (actual time=628..628 rows=50 loops=1)
    -> Sort: r.rated_at DESC, r.user_id DESC, r.movie_id DESC, limit input to 50 row(s) per chunk  (cost=94478 rows=931235) (actual time=628..628 rows=50 loops=1)
        -> Filter: ((r.rating = 5) and (r.rated_at >= TIMESTAMP'2001-01-01 00:00:00') and (r.rated_at < TIMESTAMP'2001-01-08 00:00:00'))  (cost=94478 rows=931235) (actual time=1.4..627 rows=1110 loops=1)
            -> Table scan on r  (cost=94478 rows=931235) (actual time=1.4..500 rows=1e+6 loops=1)
```

Narrow composite candidate, recorded EXPLAIN ANALYZE:

```text
-> Limit: 50 row(s)  (cost=225 rows=50) (actual time=0.0595..0.0721 rows=50 loops=1)
    -> Filter: ((r.rating = 5) and (r.rated_at >= TIMESTAMP'2001-01-01 00:00:00') and (r.rated_at < TIMESTAMP'2001-01-08 00:00:00'))  (cost=225 rows=1110) (actual time=0.0592..0.0692 rows=50 loops=1)
        -> Covering index range scan on r using mlx_rating_date over (rating = 5 AND '2001-01-01 00:00:00' <= rated_at < '2001-01-08 00:00:00') (reverse)  (cost=225 rows=1110) (actual time=0.0578..0.0629 rows=50 loops=1)
```

## Q3: removing a small sort does not guarantee lower latency

**Question:** What has user 1 rated, newest first?

The baseline already uses the leftmost user_id of the clustered `(user_id, movie_id)` primary key to retrieve 53 ratings. It sorts those records and performs 53 primary-key movie lookups in an indexed nested-loop join. The added `(user_id, rated_at)` index supplies the history order in reverse, removing the explicit sort. The join to movies remains, and the new index does not cover the rating value.

The median changes from 0.772 to 0.819 ms, about 6.01% higher, with overlapping observed timing ranges. This supports **no demonstrated latency improvement for this small history**, not a statistically established slowdown or a claim that the index never helps. Histories with different cardinalities were not benchmarked.

Baseline, recorded EXPLAIN ANALYZE:

```text
-> Nested loop inner join  (cost=24.2 rows=53) (actual time=0.0469..0.139 rows=53 loops=1)
    -> Sort: r.rated_at DESC, r.movie_id DESC  (cost=5.63 rows=53) (actual time=0.0413..0.0435 rows=53 loops=1)
        -> Index lookup on r using PRIMARY (user_id=1)  (cost=5.63 rows=53) (actual time=0.0146..0.0202 rows=53 loops=1)
    -> Single-row index lookup on m using PRIMARY (movie_id=r.movie_id)  (cost=0.252 rows=1) (actual time=0.00167..0.00169 rows=1 loops=53)
```

Candidate, recorded EXPLAIN ANALYZE:

```text
-> Nested loop inner join  (cost=24.4 rows=53) (actual time=0.113..0.178 rows=53 loops=1)
    -> Index lookup on r using mlx_user_date (user_id=1) (reverse)  (cost=5.82 rows=53) (actual time=0.104..0.112 rows=53 loops=1)
    -> Single-row index lookup on m using PRIMARY (movie_id=r.movie_id)  (cost=0.252 rows=1) (actual time=0.00108..0.00111 rows=1 loops=53)
```

## Q2: covering a join lookup while aggregation remains

**Question:** Which Comedy films rank highest after requiring at least 100 ratings, returning the top 20?

The plans use the genre membership index to find 1,200 Comedy catalog movies, look up movie records by primary key, and retrieve their ratings. The nested-loop pipeline processes 356,580 rating rows. Temporary aggregation produces 1,163 rated movie groups; 704 meet the HAVING threshold; the final sort ranks them and LIMIT keeps 20. The gap between 1,200 catalog matches and 1,163 rated groups follows from the inner join excluding movies without ratings.

The baseline rating lookup uses the movie_id foreign-key index and needs rating values from clustered records. `(movie_id, rating)` changes this to a covering lookup, reducing that lookup work. It cannot directly order a computed AVG across groups, so temporary aggregation, HAVING and the final sort remain.

The median decreases from 6,546.214 to 4,831.242 ms, about **26.20% lower** (1.35 times baseline/candidate). It is a smaller improvement than Q4 because much of the aggregation and ranking work still has to happen.

Baseline, recorded EXPLAIN ANALYZE:

```text
-> Limit: 20 row(s)  (actual time=6723..6723 rows=20 loops=1)
    -> Sort: average_rating DESC, rating_count DESC, m.movie_id  (actual time=6723..6723 rows=20 loops=1)
        -> Filter: (`count(0)` >= 100)  (actual time=6722..6722 rows=704 loops=1)
            -> Table scan on <temporary>  (actual time=6722..6722 rows=1163 loops=1)
                -> Aggregate using temporary table  (actual time=6722..6722 rows=1163 loops=1)
                    -> Nested loop inner join  (cost=149233 rows=401702) (actual time=2.08..2409 rows=356580 loops=1)
                        -> Nested loop inner join  (cost=542 rows=1200) (actual time=0.0573..17.7 rows=1200 loops=1)
                            -> Covering index lookup on mg using fk_mg_genre (genre_id='5')  (cost=122 rows=1200) (actual time=0.0495..1.66 rows=1200 loops=1)
                            -> Single-row index lookup on m using PRIMARY (movie_id=mg.movie_id)  (cost=0.25 rows=1) (actual time=0.0122..0.0123 rows=1 loops=1200)
                        -> Index lookup on r using fk_ratings_movie (movie_id=mg.movie_id)  (cost=90.5 rows=335) (actual time=1.08..1.93 rows=297 loops=1200)
```

Candidate, recorded EXPLAIN ANALYZE:

```text
-> Limit: 20 row(s)  (actual time=5118..5118 rows=20 loops=1)
    -> Sort: average_rating DESC, rating_count DESC, m.movie_id  (actual time=5118..5118 rows=20 loops=1)
        -> Filter: (`count(0)` >= 100)  (actual time=5117..5118 rows=704 loops=1)
            -> Table scan on <temporary>  (actual time=5117..5118 rows=1163 loops=1)
                -> Aggregate using temporary table  (actual time=5117..5117 rows=1163 loops=1)
                    -> Nested loop inner join  (cost=31390 rows=291885) (actual time=0.0805..440 rows=356580 loops=1)
                        -> Nested loop inner join  (cost=541 rows=1200) (actual time=0.054..17.8 rows=1200 loops=1)
                            -> Covering index lookup on mg using fk_mg_genre (genre_id='5')  (cost=121 rows=1200) (actual time=0.0466..1.64 rows=1200 loops=1)
                            -> Single-row index lookup on m using PRIMARY (movie_id=mg.movie_id)  (cost=0.25 rows=1) (actual time=0.0124..0.0125 rows=1 loops=1200)
                        -> Covering index lookup on r using mlx_movie_rating (movie_id=mg.movie_id)  (cost=1.4 rows=243) (actual time=0.0635..0.289 rows=297 loops=1200)
```

## Connection to query-processing concepts

- **B+ tree access:** equality on a leading key and a range on the next key support a narrow ordered traversal in Q4. Column order and the implicit clustered-key suffix explain covering and tie ordering.
- **Selectivity and LIMIT:** the number of qualifying records is different from the number visited before the first 50 ordered matches. Early stopping changes the broad-interval tradeoff.
- **Sorting:** Q3 shows explicit sorting versus index-provided order. Q2 still sorts calculated aggregates. A sort node or filesort label does not establish disk spill. These records do not report external merge passes or enough buffer/I/O evidence to claim an external-sort experiment.
- **Joins:** the Q2 and Q3 plans use indexed nested-loop lookups. Hash joins and sort-merge joins are alternative theoretical implementations of equijoins, but neither was observed or compared in these runs; a hash join also does not inherently provide the required output order.
- **Costs and estimates:** estimated row counts differ from actual counts, especially in the broad Q4 condition. Estimated cost cannot be compared as measured time. Rows in repeated plan operations are interpreted with their loop counts, rather than treating an average inner-loop row count as the complete result size.

## Findings, limits and next steps

The strongest improvement comes from an index that supports the predicate, required order, covering projection and LIMIT together. Avoiding a small sort is insufficient by itself. Covering access improves Q2's join path while leaving its aggregation bottleneck.

These are warm-up/repeated local runs with fixed design order. They do not establish cold-cache, concurrent-user, hardware-independent or production performance, nor statistical confidence intervals. Index creation, storage growth and write overhead were not measured. The saved baseline allocation estimates should not be used to claim candidate index storage costs. The exact causes of all latency variation cannot be inferred from the plans alone.

Useful follow-up work would randomize design order, increase repetitions, compare additional user-history sizes and date windows, measure index storage and update costs, and collect disk-spill/I/O counters where appropriate. An application that needs frequent genre rankings might evaluate a maintained summary table, including its update cost and correctness implications; no such summary table is implemented here.

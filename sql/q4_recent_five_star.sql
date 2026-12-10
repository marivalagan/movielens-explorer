-- Half-open UTC date interval. Stable tie-breaking matters for LIMIT.
SELECT r.user_id, r.movie_id, r.rating, r.rated_at
FROM ratings AS r
WHERE r.rating = 5
  AND r.rated_at >= %(start)s AND r.rated_at < %(end)s
ORDER BY r.rated_at DESC, r.user_id DESC, r.movie_id DESC
LIMIT 50;

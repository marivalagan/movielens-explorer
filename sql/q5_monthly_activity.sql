-- Keep the WHERE predicate on the raw date column so a date index is usable.
-- Group by year AND month, never month number alone. Only active months appear.
SELECT DATE_FORMAT(r.rated_at, '%Y-%m') AS rating_month,
       COUNT(*) AS rating_count
FROM ratings AS r
WHERE r.rated_at >= %(start)s AND r.rated_at < %(end)s
GROUP BY DATE_FORMAT(r.rated_at, '%Y-%m')
ORDER BY rating_month ASC;

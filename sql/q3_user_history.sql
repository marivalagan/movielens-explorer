SELECT m.movie_id, m.title, r.rating, r.rated_at
FROM ratings AS r
JOIN movies AS m ON m.movie_id = r.movie_id
WHERE r.user_id = %(user_id)s
ORDER BY r.rated_at DESC, r.movie_id DESC;

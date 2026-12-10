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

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

-- One selected genre, inclusive release-year range. Each movie occurs once.
SELECT m.movie_id, m.title, m.release_year, g.genre_name
FROM movies AS m
JOIN movie_genres AS mg ON mg.movie_id = m.movie_id
JOIN genres AS g ON g.genre_id = mg.genre_id
WHERE g.genre_name = %(genre)s
  AND m.release_year BETWEEN %(min_year)s AND %(max_year)s
ORDER BY m.release_year DESC, m.movie_id ASC;

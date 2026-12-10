-- MySQL 8.0.18+ (8.0 series) or 8.4 / InnoDB. Baseline indexes support integrity, not workload tuning.
-- Database creation/selection is handled by the Python loader.
CREATE TABLE users (
    user_id INT NOT NULL,
    age_group_code TINYINT NOT NULL,
    PRIMARY KEY (user_id),
    CONSTRAINT ck_age_group CHECK (age_group_code IN (1,18,25,35,45,50,56))
) ENGINE=InnoDB COMMENT='DSCI551 MovieLens Explorer v1';

CREATE TABLE movies (
    movie_id INT NOT NULL,
    title VARCHAR(255) NOT NULL,
    release_year SMALLINT NULL,
    PRIMARY KEY (movie_id)
) ENGINE=InnoDB COMMENT='DSCI551 MovieLens Explorer v1';

CREATE TABLE genres (
    genre_id SMALLINT NOT NULL,
    genre_name VARCHAR(32) NOT NULL,
    PRIMARY KEY (genre_id),
    CONSTRAINT uq_genre_name UNIQUE (genre_name)
) ENGINE=InnoDB COMMENT='DSCI551 MovieLens Explorer v1';

CREATE TABLE movie_genres (
    movie_id INT NOT NULL,
    genre_id SMALLINT NOT NULL,
    PRIMARY KEY (movie_id, genre_id),
    KEY fk_mg_genre (genre_id),
    CONSTRAINT fk_mg_movie FOREIGN KEY (movie_id) REFERENCES movies(movie_id),
    CONSTRAINT fk_mg_genre_ref FOREIGN KEY (genre_id) REFERENCES genres(genre_id)
) ENGINE=InnoDB COMMENT='DSCI551 MovieLens Explorer v1';

CREATE TABLE ratings (
    user_id INT NOT NULL,
    movie_id INT NOT NULL,
    rating TINYINT NOT NULL,
    rated_at DATETIME NOT NULL COMMENT 'UTC: source epoch seconds converted by Python',
    PRIMARY KEY (user_id, movie_id),
    KEY fk_ratings_movie (movie_id),
    CONSTRAINT ck_rating CHECK (rating BETWEEN 1 AND 5),
    CONSTRAINT fk_rating_user FOREIGN KEY (user_id) REFERENCES users(user_id),
    CONSTRAINT fk_rating_movie FOREIGN KEY (movie_id) REFERENCES movies(movie_id)
) ENGINE=InnoDB COMMENT='DSCI551 MovieLens Explorer v1';

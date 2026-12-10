"""Input errors that could silently change the application's answers."""
import unittest
from movielens.queries import parameters


class ParameterTests(unittest.TestCase):
    def test_defaults_are_utc_naive_database_dates(self):
        p = parameters()
        self.assertEqual(p['start'].isoformat(), '2001-01-01T00:00:00')
        self.assertLess(p['start'], p['end'])

    def test_empty_or_reversed_interval_rejected(self):
        for end in ['2001-01-01', '2000-12-31']:
            with self.assertRaises(ValueError):
                parameters({'start': '2001-01-01', 'end': end})

    def test_nonexistent_calendar_date_rejected(self):
        with self.assertRaises(ValueError):
            parameters({'start': '2001-02-29'})

    def test_invalid_counts_and_years_rejected(self):
        for override in [{'min_ratings': 0}, {'top_n': 1001}, {'user_id': -1},
                         {'min_year': 2000, 'max_year': 1990}]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                parameters(override)


if __name__ == '__main__':
    unittest.main()

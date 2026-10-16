import unittest
from pydantic import ValidationError
from app.api.search_input import SearchInput

class SearchTests(unittest.TestCase):
    def test_trimmed_text(self):
        self.assertEqual(SearchInput(query='  cafe nyaman  ').query, 'cafe nyaman')

    def test_empty_and_long_text(self):
        for query in ['', '   ', 'x' * 501]:
            with self.assertRaises(ValidationError):
                SearchInput(query=query)

    def test_limits(self):
        for limit in [0, 51]:
            with self.assertRaises(ValidationError):
                SearchInput(query='cafe', limit=limit)

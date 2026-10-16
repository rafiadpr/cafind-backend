import unittest
from typing import Annotated
from fastapi import FastAPI, Query
from fastapi.testclient import TestClient
from app.api.query_options import CafeQuery

app = FastAPI()

@app.get('/cafes')
def cafes(params: Annotated[CafeQuery, Query()]):
    return dict(page=params.page, limit=params.limit, shuffle=params.random_order)

class QueryTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_defaults_and_bounds(self):
        self.assertEqual(self.client.get('/cafes').json(), dict(page=1, limit=20, shuffle=False))
        for query in ['page=0', 'limit=0', 'limit=101', 'page=x', 'sort_by=unknown']:
            self.assertEqual(self.client.get('/cafes?' + query).status_code, 422)

    def test_sort_and_shuffle_combinations(self):
        for query, expected in [('sort_by=rating', False), ('sort_by=random', True),
                                ('shuffle=true&sort_by=rating', True)]:
            result = self.client.get('/cafes?page=2&limit=5&' + query)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json(), dict(page=2, limit=5, shuffle=expected))

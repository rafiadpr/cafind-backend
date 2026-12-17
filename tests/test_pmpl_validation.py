import pytest
from pydantic import ValidationError

from app.api.search_input import SearchInput
from app.services.review_comparison import parse_sizes


@pytest.mark.parametrize("query", ["  ", "x" * 501])
def test_search_input_rejects_invalid_query(query):
    with pytest.raises(ValidationError, match="query"):
        SearchInput(query=query)


@pytest.mark.parametrize("value", ["10, bukan angka", "9", "10001", " "])
def test_comparison_rejects_invalid_sample_sizes(value):
    with pytest.raises(ValueError):
        parse_sizes(value)


def test_comparison_normalizes_duplicate_sample_sizes():
    assert parse_sizes("40, 10 40 20") == [10, 20, 40]


import os

import httpx
import pytest


@pytest.fixture
def api():
    url = os.environ.get("CAFIND_PMPL_BASE_URL")
    if not url:
        pytest.skip("Set CAFIND_PMPL_BASE_URL to the isolated fixture server")
    with httpx.Client(base_url=url, timeout=120) as client:
        health = client.get("/health")
        assert health.json() == {"status": "ok", "service": "cafind-api", "env": "pmpl"}
        yield client


def test_postgresql_feed_detail_and_reviews(api):
    page = api.get("/api/v1/cafes", params={"limit": 1})
    page.raise_for_status()
    assert page.json()["total"] == 2
    assert len(page.json()["data"]) == 1
    cafe_id = "00000000-0000-0000-0000-000000000001"
    detail = api.get(f"/api/v1/cafes/{cafe_id}").json()
    assert detail["name"] == "Kafe PMPL Utara"
    assert len(detail["reviews"]) == 6
    assert any(row["aspect"] == "facility" for row in detail["absa"])
    assert api.get("/api/v1/cafes/00000000-0000-0000-0000-000000000099").status_code == 404


def test_semantic_search_uses_review_evidence_and_sbert_breaks_ties(api):
    body = {"query": "wifi cepat"}
    search = api.post("/api/v1/search", json=body)
    search.raise_for_status()
    candidates = search.json()["results"]
    assert {row["name"] for row in candidates} == {"Kafe PMPL Utara", "Kafe PMPL Selatan"}
    assert all(row["match_type"] == "review" and "Wifi cepat" in row["review_excerpt"] for row in candidates)
    tied = api.post("/api/v1/cafes/search-vibe", json=body)
    tied.raise_for_status()
    ranked = tied.json()["results"]
    assert ranked[0]["similarity_score"] > ranked[1]["similarity_score"]
    assert [row["id"] for row in candidates] == [row["id"] for row in ranked]

    indexed = api.post("/api/v1/cafes/search-vibe", json={"query": "kopi enak harga murah"})
    indexed.raise_for_status()
    top, other = indexed.json()["results"]
    assert top["name"] == "Kafe PMPL Utara"
    assert top["similarity_score"] > other["similarity_score"]
    assert len(indexed.json()["results"]) == 2


def test_absa_filter_matches_both_criteria_and_excludes_other_reviews(api):
    def search(aspects, years):
        response = api.post("/api/v1/recommend", json={"aspects": aspects, "review_max_age_years": years})
        response.raise_for_status()
        return response.json()["recommendations"]

    assert {row["name"] for row in search(["WiFi Kencang"], 1)} == {
        "Kafe PMPL Utara", "Kafe PMPL Selatan"
    }
    both = search(["WiFi Kencang", "Harga Murah"], 1)
    assert both[0]["name"] == "Kafe PMPL Utara" and both[0]["matches_all"]
    assert {item["criterion"] for item in both[0]["review_evidence"]} == {"WiFi Kencang", "Harga Murah"}
    assert both[1]["name"] == "Kafe PMPL Selatan" and not both[1]["matches_all"]


@pytest.mark.parametrize(("path", "body"), [
    ("/api/v1/search", {"query": "  "}),
    ("/api/v1/search", {"query": "kopi", "review_max_age_years": 3}),
    ("/api/v1/recommend", {"aspects": []}),
])
def test_invalid_rest_inputs(api, path, body):
    assert api.post(path, json=body).status_code == 422


def test_empty_result_keeps_popular_suggestions_separate(api):
    result = api.post("/api/v1/search", json={"query": "qzxqzx"}).json()
    assert result["results"] == [] and result["count"] == 0
    assert len(result["popular"]) == 2


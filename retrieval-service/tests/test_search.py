from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from app.main import app

URL = "https://www.lancaster.ac.uk/media/Academic-Appeals.pdf"
VECTOR = [0.1, 0.2, 0.3]


def embedding_response():
    request = httpx.Request("POST", "http://embedding-service:8002/embeddings/query")
    return httpx.Response(200, json={"embedding": VECTOR}, request=request)


def qdrant_result():
    chunk = SimpleNamespace(
        score=0.87,
        payload={
            "text": "Students may appeal within 10 working days.",
            "title": "Academic Appeals",
            "url": URL,
            "page_number": 3,
        },
    )
    return SimpleNamespace(points=[chunk])


# RET-1 (Unit): a search returns the matching chunk with everything needed for a citation [Title, p.N, URL]
def test_search_returns_chunks_with_citation_data():
    with (
        patch("httpx.AsyncClient.post", AsyncMock(return_value=embedding_response())),
        patch(
            "app.main.qdrant.query_points", AsyncMock(return_value=qdrant_result())
        ) as query_points,
    ):
        response = TestClient(app).post("/search", json={"query": "How do I appeal?", "k": 3})

    assert response.status_code == 200
    assert response.json()["results"] == [
        {
            "text": "Students may appeal within 10 working days.",
            "title": "Academic Appeals",
            "url": URL,
            "page_number": 3,
            "score": 0.87,
            "published": None,
        }
    ]

    asked = query_points.await_args.kwargs
    assert asked["collection_name"] == "marp_chunks"
    assert asked["query"] == VECTOR
    assert asked["limit"] == 3


# RET-2 (Unit): if the embedding service is down, the search answers 503 instead of crashing
def test_search_returns_503_when_embedding_service_is_down():
    with (
        patch(
            "httpx.AsyncClient.post",
            AsyncMock(side_effect=httpx.ConnectError("embedding service down")),
        ),
        patch("app.main.qdrant.query_points", AsyncMock()) as query_points,
    ):
        response = TestClient(app).post("/search", json={"query": "How do I appeal?"})

    assert response.status_code == 503
    assert response.json()["detail"] == "Search is not available"
    query_points.assert_not_awaited()


# RET-3 (Unit): with a document_url only that document is searched, and without one the uploaded
# documents are left out, so MARP answers never use them.
def test_search_filters_by_document_url():
    upload = "http://localhost:8001/documents/files/1234.pdf"

    with (
        patch("httpx.AsyncClient.post", AsyncMock(return_value=embedding_response())),
        patch(
            "app.main.qdrant.query_points", AsyncMock(return_value=qdrant_result())
        ) as query_points,
    ):
        client = TestClient(app)
        client.post("/search", json={"query": "What does it say?", "document_url": upload})
        client.post("/search", json={"query": "How do I appeal?"})

    only_upload = query_points.await_args_list[0].kwargs["query_filter"]
    only_marp = query_points.await_args_list[1].kwargs["query_filter"]
    assert only_upload.must[0].key == "url"
    assert only_upload.must[0].match.value == upload
    assert only_upload.must_not is None
    assert only_marp.must_not[0].key == "url"
    assert only_marp.must_not[0].match.text == "/documents/files/"
    assert only_marp.must is None

import logging

import httpx
from fastapi import FastAPI, HTTPException
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import FieldCondition, Filter, MatchText, MatchValue

from app.config import COLLECTION_NAME, EMBEDDING_SERVICE_URL, QDRANT_URL
from app.schemas import SearchRequest, SearchResponse, SearchResult

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()
qdrant = AsyncQdrantClient(url=QDRANT_URL)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/search", response_model=SearchResponse)
async def search(req: SearchRequest):
    try:
        # 1. Turn the question into a vector (same model as indexing).
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{EMBEDDING_SERVICE_URL}/embeddings/query",
                json={"text": req.query},
            )
            response.raise_for_status()
        vector = response.json()["embedding"]

        # 2. Find the closest chunks in Qdrant: in the uploaded document if one is given,
        # otherwise only in MARP (uploads are the urls that contain /documents/files/).
        if req.document_url:
            only = Filter(
                must=[FieldCondition(key="url", match=MatchValue(value=req.document_url))]
            )
        else:
            only = Filter(
                must_not=[FieldCondition(key="url", match=MatchText(text="/documents/files/"))]
            )
        hits = await qdrant.query_points(
            collection_name=COLLECTION_NAME,
            query=vector,
            query_filter=only,
            limit=req.k,
            with_payload=True,
        )
    except Exception:
        logger.exception("Search failed")
        raise HTTPException(status_code=503, detail="Search is not available")

    # 3. Return the text and metadata the indexer stored.
    return SearchResponse(
        results=[
            SearchResult(
                text=point.payload["text"],
                title=point.payload["title"],
                url=point.payload["url"],
                page_number=point.payload["page_number"],
                score=point.score,
                published=point.payload.get("published"),
            )
            for point in hits.points
        ]
    )

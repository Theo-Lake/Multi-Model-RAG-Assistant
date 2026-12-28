# Events

We load the MARP documents, and uploaded PDFs, with events. Four services each do one step and pass the result on through RabbitMQ, without calling each other directly.
Answering a question doesn't use events, only HTTP (see [api.md](api.md)).

| Event | Queue | Sent by | Read by |
|---|---|---|---|
| `DocumentDiscovered` | `document.discovered` | document-service | nothing yet |
| `DocumentExtracted` | `document.extracted` | document-service | chunking-service |
| `DocumentChunked` | `document.chunked` | chunking-service | embedding-service |
| `ChunksEmbedded` | `chunks.embedded` | embedding-service | indexing-service |
| `ChunksIndexed` | `chunks.indexed` | indexing-service | document-service, to show upload progress |

## Flow

```mermaid
sequenceDiagram
    participant DS as document-service
    participant MQ as RabbitMQ
    participant CS as chunking-service
    participant ES as embedding-service
    participant IS as indexing-service
    participant Q as Qdrant

    DS->>MQ: DocumentDiscovered (per PDF link)
    DS->>MQ: DocumentExtracted (per PDF)
    MQ->>CS: DocumentExtracted
    CS->>MQ: DocumentChunked
    MQ->>ES: DocumentChunked
    ES->>MQ: ChunksEmbedded
    MQ->>IS: ChunksEmbedded
    IS->>Q: save chunks
    IS->>MQ: ChunksIndexed
```

1. **Document service** finds the PDF links on the MARP page, downloads the PDFs and extracts the text of each page. It does this on start-up, or when you call `POST /documents/ingest`.
   An uploaded PDF (`POST /documents/upload`) only sends a `DocumentExtracted` event, and then goes through the same steps.
2. **Chunking service** splits each page into chunks of 100 words, with a 25-word overlap. A chunk never crosses a page, so we always know which page to cite.
3. **Embedding service** adds a vector to each chunk, made from the document title and the chunk text.
4. **Indexing service** saves the chunks in the `marp_chunks` collection in Qdrant.

Running it again doesn't create duplicates, because a chunk always gets the same ID in Qdrant and is overwritten.

If chunking, embedding or indexing fails for a document, the error is logged and the message is dropped. The next ingestion tries that document again. A PDF that can't be downloaded gets no `DocumentExtracted` event; it's listed under `failed` in the `/documents/ingest` response.

## Messages

Each message is plain JSON, sent to the default exchange with the queue name as routing key. Queues and messages survive a RabbitMQ restart.

The schemas are in the code: [document](../document-service/app/models.py), [chunking](../chunking-service/app/schemas.py), [embedding](../embedding-service/app/schemas.py) and [indexing](../indexing-service/app/schemas.py).

The examples below use the *Collaborative Teaching Partnerships* PDF. Long values are cut with `...`, and only the first page or chunk is shown.

### DocumentDiscovered

One per PDF link, sent before anything is downloaded.

```json
{ "title": "Collaborative Teaching Partnerships", "url": ".../marp/CTP.pdf" }
```

### DocumentExtracted

One per PDF, with the text of every page. `published` is the PDF's modification date, or `null` if it has none.

```json
{
  "document": {
    "title": "Collaborative Teaching Partnerships",
    "url": ".../marp/CTP.pdf",
    "published": "2026-09-07T08:17:32+01:00",
    "pages": [
      { "page_number": 1, "text": "Academic Quality, Standards and Conduct \nStudent and Education Services ..." }
    ]
  }
}
```

### DocumentChunked

One per PDF, with all its chunks. The `id` is made of the PDF name, page and chunk number. The `metadata` is what we later use for citations.

```json
{
  "document": {
    "title": "Collaborative Teaching Partnerships",
    "url": ".../marp/CTP.pdf",
    "published": "2026-09-07T08:17:32+01:00"
  },
  "chunks": [
    {
      "id": "CTP-p1-c0",
      "text": "Academic Quality, Standards and Conduct Student and Education Services ...",
      "metadata": {
        "title": "Collaborative Teaching Partnerships",
        "url": ".../marp/CTP.pdf",
        "published": "2026-09-07T08:17:32+01:00",
        "page_number": 1,
        "chunk_index": 0
      }
    }
  ]
}
```

### ChunksEmbedded

The same chunks, each with its vector (`embedding`), plus the model that made them. `metadata` is unchanged, so it's shortened here.

```json
{
  "document": { "title": "Collaborative Teaching Partnerships", "url": ".../marp/CTP.pdf" },
  "model": "BAAI/bge-small-en-v1.5",
  "dimension": 384,
  "chunks": [
    {
      "id": "CTP-p1-c0",
      "text": "Academic Quality, Standards and Conduct Student and Education Services ...",
      "metadata": { "page_number": 1, "...": "..." },
      "embedding": [-0.0572, -0.0099, 0.046, "..."]
    }
  ]
}
```

### ChunksIndexed

One per PDF, sent once all its chunks are in Qdrant. The document service reads it to know when an uploaded PDF is ready (`GET /documents/status`).

```json
{ "title": "Collaborative Teaching Partnerships", "url": ".../marp/CTP.pdf", "chunk_count": 178, "collection": "marp_chunks" }
```

## Seeing the events

Open http://localhost:15672 (`guest` / `guest`) and go to **Queues**, or run:

```bash
docker compose exec rabbitmq rabbitmqctl list_queues name messages
```

After an ingestion, `document.discovered` keeps filling up because nothing reads it yet. The other four should be empty.

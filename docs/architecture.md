# Architecture

The system has eight services of our own plus three pieces of infrastructure (PostgreSQL, RabbitMQ, Qdrant).
They all run as separate containers on one Docker network (`chatbot-network`) and reach each other by container name.
No service imports another service's code; they only communicate over HTTP or RabbitMQ.

## Communication

```mermaid
flowchart LR
    FE[frontend :4200]
    BE[orchestrator :8080]
    RS[retrieval-service :8003]
    DS[document-service :8001]
    CS[chunking-service :8004]
    ES[embedding-service :8002]
    IS[indexing-service :8005]
    LP[llm-proxy :8000]
    DB[(PostgreSQL :5432)]
    Q[(Qdrant :6333)]
    MQ{{RabbitMQ :5672}}
    OR[(OpenRouter)]
    MARP[(MARP website)]

    FE -->|HTTP| BE
    FE -->|HTTP| DS
    BE -->|HTTP| RS
    BE -->|HTTP| LP
    RS -->|HTTP| ES
    BE -->|JDBC| DB
    RS -->|HTTP| Q
    IS -->|HTTP| Q
    LP -->|HTTPS| OR
    DS -->|HTTPS| MARP
    DS -.->|events| MQ
    MQ <-.->|events| CS
    MQ <-.->|events| ES
    MQ <-.->|events| IS
```

Solid lines are synchronous calls. Dotted lines are asynchronous events.

| From | To | How | What for |
|---|---|---|---|
| frontend | orchestrator | HTTP | All chat actions |
| frontend | document-service | HTTP `POST /documents/upload` | Upload a PDF to ask questions about |
| orchestrator | retrieval-service | HTTP `POST /search` | Get the 10 closest chunks for a question |
| orchestrator | llm-proxy | HTTP `POST /llm/generate` | Get the answer |
| orchestrator | llm-proxy | HTTP `POST /llm/council` | AI Council: two answers, the judge's choice first |
| retrieval-service | embedding-service | HTTP `POST /embeddings/query` | Turn the question into a vector |
| retrieval-service | Qdrant | HTTP (qdrant-client) | Vector search |
| orchestrator | PostgreSQL | JDBC (Spring Data JPA) | Save chats and messages |
| document-service | chunking-service | RabbitMQ `document.extracted` | Pass on the extracted text |
| chunking-service | embedding-service | RabbitMQ `document.chunked` | Pass on the chunks |
| embedding-service | indexing-service | RabbitMQ `chunks.embedded` | Pass on the chunks with their vectors |
| indexing-service | Qdrant | HTTP (qdrant-client) | Save the chunks and vectors |
| indexing-service | document-service | RabbitMQ `chunks.indexed` | Know when an uploaded PDF is ready |
| frontend | document-service | HTTP `GET /documents/status` | Show upload progress, block questions until it's indexed |
| document-service | nobody yet | RabbitMQ `document.discovered` | Show progress |
| llm-proxy | OpenRouter | HTTPS | LLM call |

Answering a question is synchronous because the user is waiting for the reply.
Loading documents is event-based because it is a long background job and nobody is waiting on it.
Events are described in [events.md](events.md), endpoints in [api.md](api.md).

## Answering a question

```mermaid
sequenceDiagram
    participant FE as frontend
    participant BE as orchestrator
    participant DB as PostgreSQL
    participant RS as retrieval-service
    participant ES as embedding-service
    participant Q as Qdrant
    participant LP as llm-proxy
    participant OR as OpenRouter

    FE->>BE: POST /api/chats/{id}/messages
    BE->>DB: save question
    BE->>RS: POST /search (k=10)
    RS->>ES: POST /embeddings/query
    ES-->>RS: vector
    RS->>Q: nearest chunks
    Q-->>RS: chunks + metadata
    RS-->>BE: results
    BE->>BE: drop chunks with score below 0.57 (MARP only)
    alt no chunk left, or retrieval failed
        BE->>DB: save fixed "couldn't find anything" answer
    else at least one chunk
        BE->>BE: build prompt with numbered passages
        BE->>LP: POST /llm/generate
        LP->>OR: chat completion
        OR-->>LP: answer
        LP-->>BE: answer with passage numbers
        BE->>BE: replace numbers with [Title, p.N, URL]
        BE->>DB: save answer
    end
    BE-->>FE: question + answer
```

The minimum score and the "no LLM call without passages" branch were added in Sprint 2 (PR #97, 15.12).
Before that, the model got the question even when nothing relevant was found, and could answer from its own knowledge and make up regulations.
A short follow-up question (6 words or fewer) is searched together with the previous question, so "What about postgrads?" finds the right passages.

With an uploaded PDF, the frontend sends its `documentUrl` with each question. The search then only looks in that PDF, no chunks are dropped for a low score,
and the prompt has rules for a document instead of the MARP rules (see [rag.md](rag.md)).

The AI Council (`POST /api/chats/{id}/messages/council`) follows the same steps, but calls `POST /llm/council` instead.
The llm-proxy asks both models at the same time, then asks the judge model which answer is better.
See [multi-model-council.md](features/multi-model-council.md).

## Where data lives

| Store | Contents | Written by |
|---|---|---|
| PostgreSQL (`chats`, `messages` tables) | Chat history | orchestrator |
| Qdrant (`marp_chunks` collection) | Chunk text, vector (384, cosine) and metadata: title, url, published, page_number, chunk_index | indexing-service |
| RabbitMQ queues | Events waiting to be read | document, chunking, embedding and indexing services |
| `uploads-data` volume (`/app/uploads`) | Uploaded PDFs, as `<uuid>.pdf` | document-service |

PostgreSQL, Qdrant and the uploaded PDFs use Docker volumes, so their data survives `docker compose down`.
The MARP PDFs themselves aren't stored; they are downloaded and processed in memory.
Uploaded PDFs are stored, because their citations link to them.

## Main design decisions

- **One job per service.** Chunking, embedding and indexing used to be one service. Now each is separate, so we can change, test or restart one without touching the others.
- **One LLM proxy.** Only the llm-proxy has the OpenRouter key. The orchestrator never deals with OpenRouter directly.
- **No LLM call without passages.** If retrieval finds nothing relevant, the orchestrator answers with a fixed message instead of letting the model guess (Sprint 2, PR #97).
- **Small paid models.** The chat models are small (8–12B), cheap OpenRouter models without reasoning mode. Free models were often rate-limited, and reasoning models were slow (Sprint 2, PR #94).
- **A separate judge model.** The AI Council's judge (`mistralai/mistral-nemo`) is never one of the answering models, so it doesn't judge its own answer (Sprint 2, PR #94).
- **Chunks never cross a page.** Each chunk is 100 words with a 25-word overlap, cut within one page. That way every chunk has exactly one page number to cite.
- **Same model for chunks and questions.** The retrieval service doesn't load the model. It asks the embedding service, so both sides always use the same model.
- **Model inside the image.** The embedding model is downloaded when the image is built, so the container starts without internet access to Hugging Face.
- **Repeatable indexing.** Chunk point IDs are derived from the PDF name, page and chunk number. Re-running ingestion overwrites the same points instead of adding duplicates.
  Uploaded PDFs are named with a random UUID, so they never overwrite MARP chunks or each other.
- **Uploads kept apart from MARP.** Uploaded chunks go into the same `marp_chunks` collection, but a MARP question never searches them, and a question about an upload only searches that PDF.
- **Start-up order.** Compose waits for health checks:
  - The orchestrator waits for the database, the retrieval service and the llm-proxy.
  - The retrieval service waits for the embedding service.
  - The document, chunking, embedding and indexing services wait for RabbitMQ. The indexing service also waits for Qdrant to start.

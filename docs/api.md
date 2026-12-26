# API

All services use JSON over HTTP. The frontend talks to the orchestrator, and to the document service to upload a PDF; the other APIs are called between services inside the Docker network.
Nothing needs authentication, and the orchestrator and the document service only accept CORS requests from `http://localhost:4200`.
The Python services also have an interactive API page at `/docs` (e.g. http://localhost:8003/docs).

| Service | Inside Docker | From your machine | Called by |
|---|---|---|---|
| orchestrator | `http://orchestrator:8080` | http://localhost:8080 | frontend |
| retrieval-service | `http://retrieval-service:8003` | http://localhost:8003 | orchestrator |
| llm-proxy | `http://llmproxy:8000` | http://localhost:8000 | orchestrator |
| embedding-service | `http://embedding-service:8002` | http://localhost:8002 | retrieval-service |
| document-service | `http://document-service:8001` | http://localhost:8001 | frontend (PDF upload); MARP ingestion runs on start-up |
| chunking-service | `http://chunking-service:8004` | http://localhost:8004 | – (uses RabbitMQ) |
| indexing-service | `http://indexing-service:8005` | http://localhost:8005 | – (uses RabbitMQ) |

The chunking and indexing services only have a `/health` endpoint. They get their work from RabbitMQ (see [events.md](events.md)).

The examples are real responses from our system. Long texts and vectors are shortened, and `…/marp/` stands for
`https://www.lancaster.ac.uk/media/lancaster-university/content-assets/documents/student-based-services/asq/marp/`.

## Orchestrator (port 8080)

| Endpoint | Body | Success | Errors |
|---|---|---|---|
| `GET /api/chats` | – | `200`, list of chats | – |
| `POST /api/chats` | `{"title": "..."}` | `201`, the new chat | – |
| `GET /api/chats/{id}` | – | `200`, the chat (without messages) | `404` if missing* |
| `PUT /api/chats/{id}` | `{"title": "..."}` | `200`, the renamed chat | `404` if missing* |
| `DELETE /api/chats/{id}` | – | `204`, chat and its messages deleted | `404` if missing* |
| `GET /api/chats/{chatId}/messages` | – | `200`, messages oldest first | `404` if missing |
| `POST /api/chats/{chatId}/messages` | `{"content", "model", "documentUrl"}` | `201`, question + answer | `404` if missing, `502` if the LLM fails** |
| `POST /api/chats/{chatId}/messages/council` | `{"content", "models", "documentUrl"}` | `201`, question + judge's choice + other answer | `400` for 0 or more than 2 models, `404` if missing, `502` if both models fail** |

\* Until 15.12 these returned `500`, because [ChatService.java](../orchestrator/src/main/java/com/example/orchestrator/service/ChatService.java) threw a plain `RuntimeException`. Fixed in PR #100.

\*\* The question is deleted again, so the chat doesn't keep a question without an answer. Until 15.12 this returned `500` and kept the question. Fixed in PR #100.

`documentUrl` is optional in both. It is the `url` returned by `POST /documents/upload`: the question is then answered from that PDF instead of MARP.

The council endpoint was added in PR #75 (07.12) and changed to use a judge model in PR #94 (13.12).
It is described in [multi-model-council.md](features/multi-model-council.md).

A chat is `{"id": 11, "title": "Chat"}`. A message looks like this:

| Field | Description |
|---|---|
| `id` | Message ID |
| `content` | Question or answer text |
| `role` | `user` or `assistant` |
| `model` | OpenRouter model ID chosen for this message |
| `createdAt` | Local time it was saved, no time zone |
| `judgesChoice` | AI Council only: `true` for the judge's choice, `false` for the other answer, `null` for every other message. Added in PR #94 (13.12) |

### Asking a question: `POST /api/chats/{chatId}/messages`

This is the main RAG endpoint.

```json
{ "content": "How long do I have to appeal after my exam?", "model": "meta-llama/llama-3.1-8b-instruct" }
```

The orchestrator ([MessageService.java](../orchestrator/src/main/java/com/example/orchestrator/service/MessageService.java)):

1. saves the question as a `user` message,
2. asks the retrieval service for the 10 closest chunks (`POST /search`, `k = 10`), from MARP, or only from the uploaded PDF if `documentUrl` is set.
   A short follow-up question (6 words or fewer, e.g. "What about postgrads?") is searched together with the previous question,
3. drops chunks with a score below `0.57` (`RETRIEVAL_MIN_SCORE`). This step is skipped for an uploaded PDF,
4. if **no chunk is left**, or retrieval failed, it does **not** call the LLM. It saves and returns a fixed answer instead:
   "I couldn't find anything about this in the MARP regulations. Try rephrasing your question or using more specific terms.", with `model` set to `MARP Assistant`.
   For an uploaded PDF the answer says "in the uploaded document" instead of "in the MARP regulations",
5. otherwise it builds a system prompt with the MARP rules, or the rules for an uploaded PDF (see [rag.md](rag.md)), and the chunks, numbered `[1]`, `[2]` and so on,
6. sends that prompt plus the latest 10 messages of the chat to the LLM proxy (`MAX_HISTORY_MESSAGES`). Council answers the judge did not pick are left out,
7. replaces the numbers the model cites, such as `[2]`, with `[Title, p.N, URL]`,
8. saves the answer as an `assistant` message and returns both.

The first answer in a chat also sets the chat's title: the model writes a short title, or the question is used if that fails.

Steps 2–5 were added in PR #97 (15.12). Before that, every question went to the LLM, with or without MARP passages.

This response was recorded in Sprint 1, before the models were changed in PR #94 (13.12):

```json
[
  { "id": 51, "role": "user", "model": "nvidia/nemotron-3.5-super-vl:free", "createdAt": "2026-11-11T08:14:58.451857",
    "content": "How long do I have to appeal after my exam?" },
  { "id": 52, "role": "assistant", "model": "nvidia/nemotron-3.5-super-vl:free", "createdAt": "2026-11-11T08:15:02.679663",
    "content": "You normally have **15 calendar days** from the formal publication of your results to appeal. MBChB students must declare their intention to appeal within **10 calendar days**.[Academic Appeals, p.3, …/marp/Academic-Appeals.pdf]" }
]
```

Things to know:
- The model ID isn't checked; any ID is passed to OpenRouter.
- The request class also has a `role` field, but it's ignored; questions are always saved as `user`.
- If retrieval fails, the user gets the fixed "couldn't find anything" answer from step 4.
- If the LLM fails, the question is deleted again and the orchestrator returns `502`, so the chat never keeps a question with no answer.

`GET /api/chats/{chatId}/messages` returns the same message objects for the whole chat.

## Retrieval service (port 8003)

### `POST /search`

Turns the query into a vector (via the embedding service) and returns the closest chunks from the `marp_chunks` collection in Qdrant, best first.

| Request field | Rules |
|---|---|
| `query` | string, at least 1 character |
| `k` | integer 1–20, default 5 |
| `document_url` | string, optional. Set: only chunks of the PDF with this `url`. Not set: only MARP; chunks whose `url` contains `/documents/files/` (uploaded PDFs) are left out |

```json
{ "query": "How long do I have to appeal after my results are published?", "k": 2 }
```

```json
{
  "results": [
    { "title": "Academic Appeals", "url": "…/marp/Academic-Appeals.pdf", "page_number": 10,
      "score": 0.7623852, "published": "2026-09-07T08:05:07+01:00",
      "text": "MARP 2026-27 Academic Appeals Version 1.0 9 AA 4.2 Students should normally have completed all internal appeals procedures ..." },
    { "title": "Academic Appeals", "url": "…/marp/Academic-Appeals.pdf", "page_number": 3,
      "score": 0.75770295, "published": "2026-09-07T08:05:07+01:00",
      "text": "Students who want to appeal and are eligible to do so in accordance with AA 1.5 and AA 1.6 must appeal within 15 calendar days ..." }
  ]
}
```

`score` is cosine similarity (higher is closer) and `published` is the PDF's modification date or `null`.
The retrieval service has no minimum score, so you always get `k` results, even if none are relevant.
The orchestrator filters out MARP results below `0.57` itself (see step 3 above).

Errors: `422` for an empty query or `k` outside 1–20; `503` `{"detail": "Search is not available"}` if the embedding service or Qdrant is down.

## Embedding service (port 8002)

Both endpoints use `BAAI/bge-small-en-v1.5` and return 384-number vectors.

### `POST /embeddings/query`

Embeds one text. The retrieval service uses this for questions.

```json
{ "text": "How long do I have to appeal my exam result?" }
```
```json
{ "model": "BAAI/bge-small-en-v1.5", "dimension": 384, "embedding": [-0.0585, 0.0047, 0.0112, "...384 numbers"] }
```

Empty or whitespace-only `text` gives `422`.

### `POST /embeddings/chunks`

Embeds 1–256 chunks and returns each `id` and `metadata` unchanged with its vector.
Our own pipeline doesn't use it, because it gets its chunks from RabbitMQ. It's there for embedding chunks over HTTP.

```json
{ "chunks": [ { "id": "CTP-p15-c2", "text": "External examiners are appointed by the University.", "metadata": { "page_number": 15 } } ] }
```
```json
{ "model": "BAAI/bge-small-en-v1.5", "dimension": 384,
  "embeddings": [ { "id": "CTP-p15-c2", "embedding": [-0.0102, 0.0547, 0.0697, "...384 numbers"], "metadata": { "page_number": 15 } } ] }
```

`id` and `text` can't be empty, IDs must be unique, and `metadata` is optional.

Errors: `422` if a rule is broken (e.g. `"chunk ids must be unique"`); `500` `{"detail": "Failed to generate embeddings"}` if the model fails.

## LLM proxy (port 8000)

### `POST /llm/generate`

Forwards a conversation to OpenRouter and returns the reply. The proxy adds the API key, so no other service has it.
`role` is `system`, `user` or `assistant`. Below is what the orchestrator sends (prompt and passages shortened).
The full system prompt has 9 rules and is `SYSTEM_PROMPT` in [MessageService.java](../orchestrator/src/main/java/com/example/orchestrator/service/MessageService.java). It was rewritten in PR #97 (15.12).
For an uploaded PDF the orchestrator sends `DOCUMENT_PROMPT` instead, from the same file.

```json
{
  "model": "meta-llama/llama-3.1-8b-instruct",
  "messages": [
    { "role": "system", "content": "You are the MARP Assistant for Lancaster University. You answer questions about the Manual of Academic Regulations and Procedures (MARP) using ONLY the passages below.\n\nRules:\n1. Use only facts stated in the passages. ...\n9. Be concise and clear. ...\n\nMARP passages:\n\n[1] Academic Appeals (published 2026-09-07T08:05:07+01:00)\n1.5 and AA 1.6 must appeal within 15 calendar days ...\n\n" },
    { "role": "user", "content": "How long do I have to appeal after my exam?" }
  ]
}
```
```json
{ "model": "meta-llama/llama-3.1-8b-instruct", "content": "You have **15 calendar days** ... [1]" }
```

If OpenRouter times out (60 s), returns an error or can't be reached, the proxy logs why and returns `500`.

### `POST /llm/council`

Asks several models the same conversation at the same time, then asks a **judge model** which answer is better.
Added in PR #75 (07.12); the judge was added in PR #94 (13.12). See [multi-model-council.md](features/multi-model-council.md).

```json
{
  "models": ["meta-llama/llama-3.1-8b-instruct", "google/gemma-3-12b-it"],
  "messages": [ { "role": "system", "content": "..." }, { "role": "user", "content": "How long do I have to appeal after my exam?" } ]
}
```
```json
[
  { "model": "google/gemma-3-12b-it", "content": "Appeals must be made within 15 days ..." },
  { "model": "meta-llama/llama-3.1-8b-instruct", "content": "You have 15 days ..." }
]
```

- The **judge's choice is always first**. The judge is `mistralai/mistral-nemo` (`JUDGE_MODEL` in `llm-proxy/app/config.py`).
- The judge gets the question, the passages (from MARP or the uploaded PDF) and both answers, and replies `A` or `B`. If it fails or replies with anything else, the first answer is kept.
- A model that fails is left out of the list. If only one answer is left, the judge is not called.
- `502` `{"detail": "All council models failed"}` if every model fails.

## Document service (port 8001)

### `POST /documents/ingest`

Runs the ingestion again: finds the PDF links on the MARP page, downloads and extracts the PDFs, and publishes the events in [events.md](events.md).
It also runs automatically on start-up. No body is needed, and it only returns when everything is done.

The response has `documents` (every extracted document, same shape as in `DocumentExtracted`) and `failed` (`title`, `url`, `error` for each failed download).
It contains the full text of every PDF, so it's large.

### `POST /documents/upload`

Takes one PDF as `multipart/form-data` in the field `file`. The service extracts its text, saves it as `<uuid>.pdf` in the `uploads-data` volume
and publishes one `DocumentExtracted` event, so it goes through the same chunking, embedding and indexing as MARP.
It answers as soon as the event is sent; indexing takes a few more seconds.

| Response field | Description |
|---|---|
| `title` | The file name without `.pdf`, brackets, quotes and line breaks, at most 100 characters. `Uploaded PDF` if nothing is left |
| `url` | `<PUBLIC_URL>/documents/files/<uuid>.pdf`. Send it as `documentUrl` with a question. `PUBLIC_URL` defaults to `http://localhost:8001` |

The file name the browser sends is only used for the title, never as a path.

Errors: `400` if the file doesn't start with `%PDF` or can't be read as a PDF; `413` if it's larger than 20 MB;
`422` if no text can be extracted, for example from a scanned PDF. Nothing is saved or published in these cases.

### `GET /documents/status?url=<url>`

Says whether an uploaded PDF is indexed yet. `url` is the `url` returned by the upload. The frontend asks every 2 seconds and blocks questions until `ready` is `true`.

```json
{ "ready": false, "ahead": 12 }
```

`ahead` is how many documents are still in the pipeline before this one. The service keeps a list of the documents it has sent on that aren't indexed yet,
and removes each one when its `ChunksIndexed` event arrives. The list is kept in memory, so after a restart of the service every url counts as ready.

### `GET /documents/files/<uuid>.pdf`

Returns an uploaded PDF. Citations of uploaded PDFs link here, with `#page=N` added by the frontend. `404` if the file doesn't exist.

## Health checks

| Service | `GET /health` returns |
|---|---|
| llm-proxy | `{"message": "LLM endpoint is healthy", "status": "ok"}` |
| document-service | `{"status": "ok"}` |
| embedding-service | `{"status": "ok", "model": "BAAI/bge-small-en-v1.5", "dimension": 384}` |
| chunking-service | `{"status": "ok"}` |
| indexing-service | `{"status": "ok"}` |
| retrieval-service | `{"status": "ok"}` |

Docker Compose checks all of these except the document service. For the orchestrator it uses `GET /actuator/health`.

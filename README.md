# Multi-Model-RAG-Assistant

[![CI](https://img.shields.io/github/actions/workflow/status/Theo-Lake/Multi-Model-RAG-Assistant/CI.yml?branch=main&label=Multi-Model-RAG-Assistant-CI&logo=github)](https://github.com/Theo-Lake/Multi-Model-RAG-Assistant/actions/workflows/CI.yml)


A chatbot that answers questions about Lancaster University's
[Manual of Academic Regulations and Procedures (MARP)](https://www.lancaster.ac.uk/academic-standards-and-quality/regulations-and-policies/manual-of-academic-regulations-and-procedures/).

We download the MARP PDFs, split them into small chunks, and store them in a vector database.
When you ask a question, the most relevant chunks are found and passed to an LLM through OpenRouter.
The LLM is told to answer only from those chunks and to cite them. The orchestrator adds the title, page and link to each citation.

You can also upload your own PDF. Until you remove it or start a new chat, questions are answered from that PDF instead of MARP, also in other chats you open.

The project is split into several small services that talk to each other over HTTP and RabbitMQ.
## Demo



https://github.com/user-attachments/assets/b7fd2628-6578-4ec1-a62f-c2188d2a1702




## Results

**Citation accuracy: 99.7%**

The [test catalogue](frontend/e2e/questions.ts) asks MARP questions and checks whether each answer cites the right PDF and page.
[`accuracy-average.sh`](accuracy-average.sh) runs it several times and averages the result, because the LLM doesn't always answer the same way.
See [docs/testing.md](docs/testing.md) for how to run it.

## Running it

You need Docker (with Docker Compose) and an OpenRouter API key.
To get a key, create an account at [openrouter.ai](https://openrouter.ai) and create a key under API Keys.
Give Docker more than 2 GB of memory. With 2 GB the embedding service runs out of memory while it indexes MARP,
and every answer says it couldn't find anything. With Colima: `colima start --memory 6`.

The services read the key from a `.env` file in the project root.
If you don't have one yet, copy the template and put your key in it:

```bash
cp .env.example .env
```

```
OPENROUTER_API_KEY=your-key-here
```

Then start everything from the project root:

```bash
docker compose up --build
```

The first build is slow because the embedding service downloads PyTorch and the embedding model.
Once it's up, open http://localhost:4200.

On start-up the MARP PDFs are fetched and indexed automatically, which takes a few minutes.
You can follow the progress with:

```bash
docker compose logs -f document-service chunking-service embedding-service indexing-service
```

To stop everything:

```bash
docker compose down       # keeps the chat history and the indexed chunks
docker compose down -v    # also deletes the database, Qdrant and uploaded PDF volumes
```

### Asking about your own PDF

In the sidebar, above the model button, there is an **Upload a PDF** box. Drop a PDF on it, or click it to choose one.

- The PDF must have selectable text (a scanned PDF is refused) and be 20 MB or smaller.
- Maths in some LaTeX-made slides can't be read, but the text around it can.
- When it's uploaded, the top bar shows `Source: <file name>` and a spinner while it's indexed, with how many documents are still ahead of it.
  Questions can be sent once it's done. Right after the app starts this can take a few minutes, because MARP is indexed first.
- Questions are then answered only from that PDF, with citations that open it on the right page.
- Click the X next to the source to go back to MARP. Starting a new chat also goes back to MARP; switching to another chat doesn't.

### Ports

| What | Where |
|---|---|
| Chat UI | http://localhost:4200 |
| Orchestrator API | http://localhost:8080 |
| LLM proxy | http://localhost:8000 |
| Document service | http://localhost:8001 |
| Embedding service | http://localhost:8002 |
| Retrieval service | http://localhost:8003 |
| Chunking service | http://localhost:8004 |
| Indexing service | http://localhost:8005 |
| RabbitMQ management UI | http://localhost:15672 (login `guest` / `guest`) |
| Qdrant dashboard | http://localhost:6333/dashboard |

Each Python service has a `GET /health` endpoint and an interactive API page at `/docs`.

## Architecture

```mermaid
flowchart LR
    user([User])
    FE[Frontend<br/>Angular]
    BE[Orchestrator<br/>Spring Boot]
    DB[(PostgreSQL)]
    RS[Retrieval service]
    DS[Document service]
    CS[Chunking service]
    ES[Embedding service]
    IS[Indexing service]
    Q[(Qdrant)]
    MQ{{RabbitMQ}}
    LP[LLM proxy]
    OR[(OpenRouter)]
    MARP[(MARP website)]

    user --> FE
    FE -- HTTP --> BE
    FE -- "POST /documents/upload" --> DS
    BE --> DB
    BE -- "POST /search" --> RS
    BE -- "POST /llm/generate<br/>POST /llm/council" --> LP
    LP --> OR
    RS -- "POST /embeddings/query" --> ES
    RS --> Q
    DS --> MARP
    DS -- "document.discovered<br/>document.extracted" --> MQ
    MQ -- "document.extracted" --> CS
    CS -- "document.chunked" --> MQ
    MQ -- "document.chunked" --> ES
    ES -- "chunks.embedded" --> MQ
    MQ -- "chunks.embedded" --> IS
    IS --> Q
    IS -- "chunks.indexed" --> MQ
```

| Service | What it does |
|---|---|
| frontend | Chat UI, list of past chats, model picker, AI Council, PDF upload |
| orchestrator | The API the frontend uses. Stores chats, gets matching chunks, builds the prompt, calls the LLM proxy |
| document-service | Finds and downloads the MARP PDFs, accepts uploaded PDFs, extracts the text page by page |
| chunking-service | Splits the extracted text into overlapping chunks |
| embedding-service | Turns chunks and questions into vectors |
| indexing-service | Saves the chunks and their vectors in Qdrant |
| retrieval-service | Returns the chunks closest to a question |
| llm-proxy | Sends prompts to OpenRouter, and runs the AI Council and its judge. The only service that holds the API key |

See [architecture.md](docs/architecture.md) and [events.md](docs/events.md) for more detail.

## Tech stack

| Part | Technology | Used for |
|---|---|---|
| Frontend | Angular 21, TypeScript, Nginx | The chat UI. Nginx serves the built app inside the container. |
| Orchestrator | Java 21, Spring Boot 4, Spring Data JPA, Maven | The main REST API, saving chats, building the RAG prompt |
| Database | PostgreSQL 17 | Storing chats and messages |
| Python services | Python (3.13 for document, chunking, embedding and indexing, 3.11 for retrieval and LLM proxy), FastAPI, Uvicorn | The six Python services |
| HTTP clients | httpx (Python), Spring `RestClient` (Java) | Calls between services and to the MARP site and OpenRouter |
| PDF processing | BeautifulSoup4, pypdf | Finding the PDF links on the MARP page, extracting text page by page |
| Embeddings | sentence-transformers with `bge-small-en-v1.5` (384 dimensions), CPU-only PyTorch | Turning chunks and questions into vectors |
| Vector database | Qdrant (cosine similarity) | Storing chunk vectors and finding the closest ones |
| Messaging | RabbitMQ 4, `aio-pika` | Events between the document, chunking, embedding and indexing services |
| LLM | Small, cheap OpenRouter models (paid, not `:free`, so rarely rate-limited): `meta-llama/llama-3.1-8b-instruct`, `google/gemma-3-12b-it`, `cohere/command-r7b-12-2024` | Generating the answers. The user picks one, or two for the AI Council |
| Council judge | OpenRouter model `mistralai/mistral-nemo`, set in `llm-proxy/app/config.py` | Picking the better of the two AI Council answers. It is not one of the answering models, so it never judges its own answer |
| Testing | pytest, JUnit 5 with Mockito and H2, Playwright | Python service tests, orchestrator unit and integration tests, end-to-end tests in the browser |
| Code style | ruff (Python), Spotless with google-java-format (Java), Prettier (frontend) | Linting and formatting, checked in CI |
| CI | GitHub Actions | Lint, tests, build and end-to-end tests on every pull request and push to `main` and `dev` |
| Deployment | Docker, Docker Compose | Building and running all services together |

## Documentation

- [Architecture](docs/architecture.md): how the services communicate, request flow, data stores, design decisions
- [API](docs/api.md): every REST endpoint with request and response examples
- [Events](docs/events.md): event schemas, example payloads and the event flow
- [Chat history](docs/features/chat-history.md): design, and what was done in Sprint 2
- [AI Council](docs/features/multi-model-council.md): two models and a judge model
- [Backlog](docs/scrum/backlog.md), [sprint log](docs/scrum/sprint-log.md) and [retrospective](docs/scrum/retrospective.md)

## Tests

The orchestrator tests run automatically in the `orchestrator-tests` container on `docker compose up`.
The orchestrator only starts if they pass. To run them yourself:

```bash
cd orchestrator && ./mvnw test
```

Each Python service has its own tests in its `tests/` folder. Run them from the service's folder, the same way CI does:

```bash
cd chunking-service
pip install -r requirements.txt pytest
python -m pytest
```

This works for `document-service`, `chunking-service`, `embedding-service`, `indexing-service`, `retrieval-service` and `llm-proxy`.
The document and embedding service images also contain their tests, so `docker compose exec document-service pytest` works too.

The end-to-end tests use Playwright and need the whole stack running (`docker compose up`):

```bash
cd frontend && npx playwright test
```

GitHub Actions ([CI.yml](.github/workflows/CI.yml)) runs all of these on every pull request, plus the formatting checks:
`ruff check .` and `ruff format --check .` (Python), `./mvnw spotless:check` (Java) and `npm run format:check` (frontend).

## Project layout

```text
frontend/            Angular chat UI (Playwright tests in frontend/e2e/)
orchestrator/        Spring Boot API
document-service/    finds, downloads and extracts the MARP PDFs
chunking-service/    splits the text into chunks
embedding-service/   turns chunks and questions into vectors
indexing-service/    saves chunks and vectors in Qdrant
retrieval-service/   /search endpoint
llm-proxy/           OpenRouter gateway, AI Council and judge
docs/                architecture, API, events, features and scrum documents
.github/workflows/   CI pipeline
docker-compose.yml
pyproject.toml       ruff settings for all Python services
.env.example
```

## How we worked

Built by a team of three over two Scrum sprints, with a backlog, sprint reviews and retrospectives ([docs/scrum](docs/scrum)).
One example of a change between sprints: chunking, embedding and indexing started as one service and were split into three in Sprint 2,
so each could be changed, tested and restarted on its own.

## Contributors

This was a three-person team project:

- Theo Scarton Lago ([@Theo-Lake](https://github.com/Theo-Lake))
- Velislav Karabelyov ([@velislav-gk](https://github.com/velislav-gk))
- Abdel Rahman Moustafa ([@AbdelRahmanM-107](https://github.com/AbdelRahmanM-107))

The [sprint log](docs/scrum/sprint-log.md) and [retrospective](docs/scrum/retrospective.md) show who worked on what.

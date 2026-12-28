# Testing

We have 84 tests. They check each service on its own, the orchestrator with a database, the whole app in a browser, and how often the chatbot cites the right source.

| Part | Tests | Tool | Runs in CI |
|---|---|---|---|
| Orchestrator | 29 | JUnit, Mockito | ✅ |
| Python services | 34 | pytest | ✅ |
| Frontend, unit | 17 | Vitest | ✅ |
| End-to-end | 3 | Playwright | ✅ |
| Test catalogue | 1 (15 questions) | Playwright | ❌ run by hand |

## Orchestrator (29)

The tests use an in-memory H2 database. The LLM proxy and the retrieval service are always replaced by fakes.

| Tests | What they check |
|---|---|
| `ChatControllerTest` (5) | Listing, opening, creating, renaming and deleting a chat |
| `MessageControllerTest` (3) | Asking a question returns `201`, a missing chat returns `404`, and the AI Council returns the judge's choice first |
| `ChatServiceTest` (2) | Saving and deleting a chat |
| `MessageServiceTest` (11) | A missing chat gives `404`, the MARP passages are sent to the LLM, passage numbers in an answer become full citations, and the MARP prompt or the uploaded PDF's prompt is used, with the PDF's title filled in |
| `ChatRepositoryTest` (1) | Deleting a chat also deletes its messages |
| `MessageRepositoryTest` (1) | A chat only returns its own messages, oldest first |
| `LLmProxyClientTest`, `RetrievalClientTest` (2) | Replies from the other two services are read correctly |
| `MessageIntegrationTest` (1) | A question and its answer are saved, from the endpoint down to the database |
| `ApplicationSmokeTest` (3) | The app starts, connects to the database and answers a request |

## Python services (34)

| Service | What the tests check |
|---|---|
| document-service (18) | Every PDF link on the MARP page is found once, ingesting sends both document events, an uploaded PDF is saved and sent on while a non-PDF is refused, its status counts the documents ahead of it, and `safe_fetch` only downloads from public addresses (13 tests: private addresses, unknown names, redirects, size and time limits) |
| chunking-service (2) | Long pages are split with an overlap, and chunks keep their page and citation data |
| embedding-service (8) | Vectors come back with the right ID and in the right order, invalid requests are rejected, and similar texts are closer to each other |
| indexing-service (2) | Chunks are saved with their citation data, and a document without text saves nothing |
| retrieval-service (3) | A search returns everything needed for a citation, gives `503` if the embedding service is down, and searches only the uploaded PDF or only MARP |
| llm-proxy (1) | A question is passed to OpenRouter and the answer is returned |

RabbitMQ, Qdrant, OpenRouter and the MARP website are replaced by fakes. The `safe_fetch` tests also fake DNS and the websites. Only one embedding test loads the real model.

## Frontend (17 unit, 3 end-to-end)

| Tests | What they check |
|---|---|
| `markdown.spec.ts` (14) | Citations become links that open the PDF on the right page, and Markdown is shown correctly |
| `textBubble.spec.ts` (3) | Answers are formatted, unsafe HTML is removed, and questions are shown as typed |
| `e2e/chat.spec.ts` (3) | Creating a chat, getting an answer from the real AI, and deleting a chat |

## Test catalogue

The catalogue has 15 questions from 10 MARP documents. Each one has the PDF and page that the answer must cite. It checks only the **citation**, not whether the answer itself is right.

| File | What it is |
|---|---|
| [questions.ts](../frontend/e2e/questions.ts) | The questions, with the expected answer, PDF and page |
| [accuracy.spec.ts](../frontend/e2e/accuracy.spec.ts) | Asks every question once and fails if fewer than 90% cite the right page |
| [accuracy-average.sh](../accuracy-average.sh) | Runs the test several times and shows the average, because the AI doesn't always answer the same way |

The expected answers and pages were checked against the PDFs. They must be checked again when MARP is updated.

It doesn't run in CI, because it makes paid AI calls and needs all PDFs to be indexed.

## How to run them

| What | Command | Needs |
|---|---|---|
| Orchestrator | `cd orchestrator && ./mvnw test` | Java 21 |
| A Python service | `cd <service> && pip install -r requirements.txt pytest && python -m pytest` | Python |
| Frontend, unit | `cd frontend && npm ci && npm test` | Node 22 |
| End-to-end | `cd frontend && npx playwright test chat.spec` | The whole app running, and an OpenRouter key with credit |
| Test catalogue | `./accuracy-average.sh` (10 runs) or `./accuracy-average.sh 3` | The same, and all PDFs indexed |

The first time, install the browser for the end-to-end tests with `npx playwright install chromium`.

`docker compose up` also runs the orchestrator tests. The orchestrator only starts if they pass.

## CI

[CI.yml](../.github/workflows/CI.yml) runs on every pull request, and on every push to `dev` and `main`. It has 5 jobs:

| Job | What it does |
|---|---|
| `lint` | Checks the Python code with ruff |
| `orchestrator` | Checks the Java formatting and runs the orchestrator tests |
| `python-services` | Runs the tests of the six Python services, each on its own |
| `frontend` | Checks the formatting, runs the unit tests and builds the app |
| `docker-build` | Starts the whole app with Docker Compose and runs the end-to-end tests |

## Formatting

CI fails if the code isn't formatted.

| Code | Tool | Check | Fix |
|---|---|---|---|
| Python | ruff, 100 characters per line | `ruff check .` and `ruff format --check .` | `ruff check --fix .` and `ruff format .` |
| Java | Spotless with google-java-format | `./mvnw spotless:check` | `./mvnw spotless:apply` |
| Frontend (`src/`) | Prettier, 100 characters per line, single quotes | `npm run format:check` | `npm run format` |

Ruff also finds unused imports and sorts the imports.

# Tier 2 feature: AI Council (two models and a judge)

> Status: implemented (orchestrator, llm-proxy and frontend).
> This replaces the earlier design, where the user picked the better answer. Now a **judge model** picks it.

## What

The user picks **two** models. Both answer the same question, and a third model, the **judge**, picks the better answer.
The chat shows the judge's choice. The other answer is kept in a **"Show second response"** dropdown under it.

**Why we chose it:** small models often give different or wrong answers. The judge looks for the answer that is supported by the MARP passages and cites them, so the student gets one clear answer and can still compare it with the other one.

### User stories

**1. As a student, I want the better of two answers picked for me, so that I don't have to compare them myself.**
- With the AI Council selected and two models ticked, each question is answered by both models.
- Only the judge's choice is shown as the answer, with the name of the model that wrote it.

**2. As a student, I want to see the other answer too, so that I can check the judge's choice.**
- "Show second response" opens the other answer, with its model name below it.
- Both answers are still there after a reload.

**3. As a student, I want to see what is happening while I wait.**
- Each model shows "is thinking...", then the chat shows "Judge model Mistral Nemo is deciding...".
- A new question can't be sent until the answer arrives. The text box keeps what was typed.

**4. As a student, I want to still get an answer when one model is down.**
- If only one of the two models answers, that answer is shown with a note saying which model failed. There is no dropdown.
- If both fail, the chat shows an error message.

## Where it fits

```mermaid
flowchart LR
    FE[frontend]:::changed
    BE[orchestrator<br/>MessageService]:::changed
    RS[retrieval-service]
    LP[llm-proxy<br/>/llm/council]:::changed
    OR[(OpenRouter)]

    FE -->|"POST messages/council"| BE
    BE -->|HTTP /search| RS
    BE -->|"POST /llm/council"| LP
    LP -->|"1. both models at the same time"| OR
    LP -->|"2. judge model"| OR

    classDef changed fill:#ffe9a8,stroke:#b58900
```

- **frontend:** the model menu has "AI Council" with **exactly 2** models ticked. It shows the judge's choice, with the other answer in a dropdown.
- **orchestrator:** `/council` builds the prompt as for a normal question, asks the llm-proxy for the answers, and saves both.
- **llm-proxy:** `/llm/council` calls the two models at the same time (`asyncio.gather`), then asks the judge for the better answer and puts it first. A model that fails is skipped.
- **retrieval, embedding, document services:** no change.

### The judge

- The judge is `mistralai/mistral-nemo`, set as `JUDGE_MODEL` in `llm-proxy/app/config.py`. It is not one of the answering models, so it never judges its own answer.
- It gets the question, the passages (from MARP or the uploaded PDF) and both answers, and replies with only `A` or `B`.
- If the judge fails, the first answer is used.
- If only one model answered, the judge is not called.

## Interfaces

### Asking: `POST /api/chats/{chatId}/messages/council`

```json
{
  "content": "How long do I have to appeal after my exam?",
  "models": ["meta-llama/llama-3.1-8b-instruct", "google/gemma-3-12b-it"]
}
```

Saves the question and the answers, and returns them with `201`: first the question, then the judge's choice, then the other answer.

```json
[
  { "id": 1, "role": "user", "content": "How long do I have to appeal after my exam?", "model": null, "createdAt": "2026-12-12T15:00:00", "judgesChoice": null },
  { "id": 2, "role": "assistant", "content": "Appeals must be made within 15 days ...", "model": "google/gemma-3-12b-it", "createdAt": "2026-12-12T15:00:08", "judgesChoice": true },
  { "id": 3, "role": "assistant", "content": "You have 15 days ...", "model": "meta-llama/llama-3.1-8b-instruct", "createdAt": "2026-12-12T15:00:08", "judgesChoice": false }
]
```

- If only one model answered, there is no third message.
- `400` if `models` is empty or has more than 2 models. `404` if the chat doesn't exist.
- If both models fail, the llm-proxy returns `502`. The orchestrator deletes the question again and returns `502` too, so the chat doesn't keep a question without an answer.

### Loading a chat: `GET /api/chats/{chatId}/messages`

Returns both council answers as separate messages. The frontend uses `judgesChoice` to put the other answer in the dropdown of the judge's choice.

### Data model

`messages` has a new column, `judgesChoice`:

| Value | Meaning |
|---|---|
| `true` | The judge's choice, or the only answer if one model failed |
| `false` | The other answer. It is not sent to the models as chat history |
| `null` | Not a council answer |

### Known limits

- **The "is deciding..." message is an estimate.** The orchestrator sends one reply when everything is done, so the frontend can't see when the judge starts. It shows the message for 2 seconds after the reply has arrived (`JUDGING_MESSAGE_MS` in `chatpage.ts`).
- **The judge's name is written in two places.** The orchestrator doesn't send it, so `JUDGE_LABEL` in `modelSelector.ts` must be updated when `JUDGE_MODEL` changes.

## Plan

| Item | Owner |
|---|---|
| llm-proxy: `POST /llm/council` and the judge | Theo Scarton Lago |
| Orchestrator: `/council`, saving both answers with `judgesChoice` | Theo Scarton Lago |
| Frontend: pick 2 models, thinking and judging messages, second response dropdown | Abdel Rahman Moustafa |

## Verification

**Automated:** `MessageControllerTest` checks that `/council` returns `201` with the judge's choice before the other answer.

**Manual (browser, real orchestrator):**
- Select AI Council: two models are ticked by default, and a third can't be ticked until one is unticked.
- Ask a question: both models show "is thinking...", then the judge "is deciding...". A new question can't be sent yet.
- One answer appears with its model name. "Show second response" opens the other one.
- Reload and reopen the chat: the answer and the dropdown are still there.
- When one of the two models fails, the other model's answer is shown with a note and no dropdown.
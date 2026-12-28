import asyncio
import logging
import time

from fastapi import FastAPI, HTTPException

from app.config import JUDGE_MODEL
from app.openrouter import call_openrouter
from app.schemas import CouncilRequest, GenerateRequest, GenerateResponse, Message

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()


@app.get("/health")
def health():
    return {"message": "LLM endpoint is healthy", "status": "ok"}


@app.post("/llm/generate")
async def generate(request: GenerateRequest):
    start = time.perf_counter()
    content = await call_openrouter(request.messages, request.model)  # call openrouter
    logger.info("Model %s answered in %.1fs", request.model, time.perf_counter() - start)
    return GenerateResponse(model=request.model, content=content)


@app.post("/llm/council")
async def generate_council(council_request: CouncilRequest):
    start = time.perf_counter()

    calls = []
    for model in council_request.models:
        calls.append(call_openrouter(council_request.messages, model))

    answers = await asyncio.gather(*calls, return_exceptions=True)
    logger.info("Council of %d models answered in %.1fs", len(calls), time.perf_counter() - start)

    responses = []
    for model, content in zip(council_request.models, answers):
        if isinstance(content, Exception):
            logger.warning("Model %s failed: %s", model, content)
            continue
        responses.append(GenerateResponse(model=model, content=content))

    if not responses:
        raise HTTPException(status_code=502, detail="All council models failed")

    if len(responses) >= 2:
        best = await pick_best(council_request.messages, responses)
        responses.insert(0, responses.pop(best))  # move the winner to the front
        logger.info("Judge %s picked %s", JUDGE_MODEL, responses[0].model)

    return responses


async def pick_best(messages: list[Message], responses: list[GenerateResponse]) -> int:
    judge_sys_message = Message(
        role="system",
        content=(
            "You judge two answers to a question about a document. "
            "The better answer is the one that is supported by the passages and cites them. "
            "Reply with ONLY the letter A or B."
        ),
    )
    question = messages[-1].content

    passages = ""
    for m in messages:
        if m.role == "system":
            passages = m.content

    judge_user_message = Message(
        role="user",
        content=(
            f"Question: {question}\n\n"
            f"Passages:\n{passages}\n\n"
            f"Answer A:\n{responses[0].content}\n\n"
            f"Answer B:\n{responses[1].content}"
        ),
    )

    try:
        reply = await call_openrouter([judge_sys_message, judge_user_message], JUDGE_MODEL)
    except Exception as e:
        logger.warning("Judge %s failed, first answer chosen: %s", JUDGE_MODEL, e)
        return 0

    return 1 if reply.strip().upper().startswith("B") else 0

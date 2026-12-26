import asyncio
import json
import logging

import aio_pika

from app.events import RABBITMQ_URL

CHUNKS_INDEXED_QUEUE = "chunks.indexed"

logger = logging.getLogger(__name__)

# The urls of the documents sent to chunking that are not indexed yet, oldest first.
# The pipeline handles documents in this order, so an upload's place in the list
# is the number of documents ahead of it.
pending = []


def mark_indexed(url):
    if url in pending:
        pending.remove(url)


async def consume():
    connection = await aio_pika.connect_robust(RABBITMQ_URL)

    async with connection:
        channel = await connection.channel()
        queue = await channel.declare_queue(CHUNKS_INDEXED_QUEUE, durable=True)

        async with queue.iterator() as messages:
            async for message in messages:
                async with message.process():
                    mark_indexed(json.loads(message.body)["url"])


async def run_consumer():
    # Retry until RabbitMQ is reachable.
    while True:
        try:
            logger.info("Listening on queue %s", CHUNKS_INDEXED_QUEUE)
            await consume()
        except Exception:
            logger.exception("Consumer stopped, retrying in 5 seconds")
            await asyncio.sleep(5)

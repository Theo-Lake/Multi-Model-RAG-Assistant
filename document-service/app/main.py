import asyncio
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.consumer import pending, run_consumer
from app.discovery import URL, fetch_html, parse_pdf_links
from app.downloader import download_all
from app.events import DOCUMENT_DISCOVERED_QUEUE, DOCUMENT_EXTRACTED_QUEUE, publish_events
from app.extractor import extract_pdf
from app.models import (
    DocumentDiscovered,
    DocumentExtracted,
    DocumentStatus,
    IngestResponse,
    UploadResponse,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Uploaded PDFs are saved here as <uuid>.pdf and served at PUBLIC_URL/documents/files/.
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))
PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:8001")
CORS_ALLOWED_ORIGIN = os.getenv("CORS_ALLOWED_ORIGIN", "http://localhost:4200")
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB


async def ingest_on_startup():
    try:
        await ingest_documents()
    except Exception:
        logger.exception("Startup ingestion failed")


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(ingest_on_startup())
    consumer = asyncio.create_task(run_consumer())
    yield
    task.cancel()
    consumer.cancel()


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=[CORS_ALLOWED_ORIGIN], allow_methods=["GET", "POST"]
)
app.mount("/documents/files", StaticFiles(directory=UPLOAD_DIR, check_dir=False), name="files")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/documents/ingest", response_model=IngestResponse)
async def ingest_documents():
    html = await fetch_html(URL)
    links = parse_pdf_links(html, URL)
    logger.info("Discovered %s PDFs", len(links))

    await publish_events(
        DOCUMENT_DISCOVERED_QUEUE,
        [DocumentDiscovered(title=link["title"], url=link["url"]) for link in links],
    )

    downloaded, failed = await download_all(links)
    logger.info("Downloaded %s PDFs, %s failed", len(downloaded), len(failed))
    documents = [extract_pdf(document) for document in downloaded]

    pending.extend(document.url for document in documents)
    await publish_events(
        DOCUMENT_EXTRACTED_QUEUE,
        [DocumentExtracted(document=document) for document in documents],
    )
    logger.info(
        "Published %s DocumentDiscovered and %s DocumentExtracted events",
        len(links),
        len(documents),
    )

    return IngestResponse(documents=documents, failed=failed)


# The title shown in citations: the file name without .pdf, brackets, quotes or line breaks.
# Browsers send quotes and line breaks in file names encoded (%22, %0A), so they are decoded first.
def upload_title(filename):
    title = re.sub(r"\.pdf$", "", unquote(filename or ""), flags=re.IGNORECASE)
    title = re.sub(r"[\r\n]+", " ", title)
    title = re.sub(r"[\[\]()\"']", "", title).strip()[:100].strip()
    return title or "Uploaded PDF"


@app.post("/documents/upload", response_model=UploadResponse)
async def upload_document(file: UploadFile):
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The PDF is larger than 20 MB")
    if not content.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Only PDF files can be uploaded")

    # The client's file name is only used for the title, never as a path.
    file_name = f"{uuid.uuid4()}.pdf"
    title = upload_title(file.filename)
    url = f"{PUBLIC_URL}/documents/files/{file_name}"

    try:
        document = extract_pdf({"title": title, "url": url, "content": content})
    except Exception:
        logger.warning("Could not read uploaded PDF %s", title, exc_info=True)
        raise HTTPException(status_code=400, detail="This PDF could not be read")
    if not any(page.text.strip() for page in document.pages):
        raise HTTPException(status_code=422, detail="No text could be extracted from this PDF")

    UPLOAD_DIR.mkdir(exist_ok=True)
    (UPLOAD_DIR / file_name).write_bytes(content)
    pending.append(url)
    await publish_events(DOCUMENT_EXTRACTED_QUEUE, [DocumentExtracted(document=document)])
    logger.info("Uploaded %s as %s", title, file_name)

    return UploadResponse(title=title, url=url)


# Whether an uploaded PDF is indexed yet, and how many documents are still ahead of it.
# A url that is not pending (also after a restart of this service) counts as ready.
@app.get("/documents/status", response_model=DocumentStatus)
def document_status(url: str):
    if url not in pending:
        return DocumentStatus(ready=True, ahead=0)
    return DocumentStatus(ready=False, ahead=pending.index(url))

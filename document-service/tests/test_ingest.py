from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.consumer import mark_indexed, pending
from app.main import app
from app.models import Document, Page

URL = "https://www.lancaster.ac.uk/media/RPL.pdf"
MARP_PAGE = '<a href="/media/RPL.pdf">Recognition of Prior Learning</a>'


# DOC-2 (Integration): ingesting sends a document.discovered and a document.extracted event.
# The MARP site, the download and the PDF reader are stubs, RabbitMQ is a mock.
def test_ingest_publishes_events():
    pdf = {"title": "Recognition of Prior Learning", "url": URL, "content": b"%PDF"}
    document = Document(title="Recognition of Prior Learning", url=URL, published=None, pages=[])

    with (
        patch("app.main.fetch_html", AsyncMock(return_value=MARP_PAGE)),
        patch("app.main.download_all", AsyncMock(return_value=([pdf], []))),
        patch("app.main.extract_pdf", return_value=document),
        patch("app.main.publish_events", AsyncMock()) as publish_events,
    ):
        response = TestClient(app).post("/documents/ingest")

    assert response.status_code == 200

    queues = [call.args[0] for call in publish_events.await_args_list]
    assert queues == ["document.discovered", "document.extracted"]


# DOC-7 (Integration): an uploaded PDF is saved under a new name and sent on as a
# document.extracted event. The PDF reader is a stub, RabbitMQ is a mock.
def test_upload_publishes_document_extracted(tmp_path):
    document = Document(
        title="Rules v2", url=URL, published=None, pages=[Page(page_number=1, text="Rule 1")]
    )

    with (
        patch("app.main.UPLOAD_DIR", tmp_path),
        patch("app.main.extract_pdf", return_value=document),
        patch("app.main.publish_events", AsyncMock()) as publish_events,
    ):
        response = TestClient(app).post(
            "/documents/upload",
            files={"file": ('Rules "[v2]".pdf', b"%PDF-1.7", "application/pdf")},
        )

    assert response.status_code == 200
    assert response.json()["title"] == "Rules v2"
    assert response.json()["url"].startswith("http://localhost:8001/documents/files/")
    assert [file.read_bytes() for file in tmp_path.iterdir()] == [b"%PDF-1.7"]
    assert publish_events.await_args.args[0] == "document.extracted"


# DOC-8 (Unit): a file that is not a PDF is refused, and nothing is saved or published.
def test_upload_refuses_files_that_are_not_pdfs(tmp_path):
    with (
        patch("app.main.UPLOAD_DIR", tmp_path),
        patch("app.main.publish_events", AsyncMock()) as publish_events,
    ):
        response = TestClient(app).post(
            "/documents/upload", files={"file": ("notes.pdf", b"hello", "application/pdf")}
        )

    assert response.status_code == 400
    assert list(tmp_path.iterdir()) == []
    publish_events.assert_not_awaited()


# DOC-9 (Unit): an upload is not ready while documents ahead of it are still being indexed,
# and is ready once its own chunks.indexed event has arrived.
def test_upload_status_counts_documents_ahead(tmp_path):
    document = Document(
        title="Rules", url=URL, published=None, pages=[Page(page_number=1, text="Rule 1")]
    )
    pending[:] = ["https://www.lancaster.ac.uk/media/Appeals.pdf"]  # a MARP PDF still in progress

    try:
        with (
            patch("app.main.UPLOAD_DIR", tmp_path),
            patch("app.main.extract_pdf", return_value=document),
            patch("app.main.publish_events", AsyncMock()),
        ):
            client = TestClient(app)
            url = client.post(
                "/documents/upload", files={"file": ("Rules.pdf", b"%PDF-1.7", "application/pdf")}
            ).json()["url"]

        def status():
            return client.get("/documents/status", params={"url": url}).json()

        assert status() == {"ready": False, "ahead": 1}
        mark_indexed("https://www.lancaster.ac.uk/media/Appeals.pdf")
        assert status() == {"ready": False, "ahead": 0}
        mark_indexed(url)
        assert status() == {"ready": True, "ahead": 0}
    finally:
        pending.clear()

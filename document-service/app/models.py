from pydantic import BaseModel


class Page(BaseModel):
    page_number: int
    text: str


class Document(BaseModel):
    title: str
    url: str
    published: str | None
    pages: list[Page]


class FailedDownload(BaseModel):
    title: str
    url: str
    error: str


class IngestResponse(BaseModel):
    documents: list[Document]
    failed: list[FailedDownload]


class DocumentDiscovered(BaseModel):
    title: str
    url: str


class DocumentExtracted(BaseModel):
    document: Document


class UploadResponse(BaseModel):
    title: str
    url: str


class DocumentStatus(BaseModel):
    ready: bool
    ahead: int

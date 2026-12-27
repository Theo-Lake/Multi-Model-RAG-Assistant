import asyncio
import socket
from unittest.mock import patch

import httpx
import pytest

from app.safe_fetch import UnsafeUrl, fetch_pdf

# Fake DNS: the IP each name points to. Names that are not here don't exist.
DNS = {
    "example.com": "93.184.216.34",
    "qdrant": "172.18.0.5",
    "metadata.example.com": "169.254.169.254",
}
PDF = b"%PDF-1.7 test"


def fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    ip = DNS.get(host, host)
    try:
        socket.inet_aton(ip)
    except OSError:
        raise socket.gaierror("Name or service not known") from None
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]


# Runs fetch_pdf with the fake DNS, and with handler playing the websites.
# Returns the result (or the error) and every request that was sent.
def fetch(link, handler=lambda request: httpx.Response(200, content=PDF)):
    sent = []

    async def website(request):
        sent.append(request)
        return await handler(request) if asyncio.iscoroutinefunction(handler) else handler(request)

    real_client = httpx.AsyncClient
    with (
        patch("socket.getaddrinfo", fake_getaddrinfo),
        patch(
            "app.safe_fetch.httpx.AsyncClient",
            lambda **options: real_client(transport=httpx.MockTransport(website), **options),
        ),
    ):
        try:
            return asyncio.run(fetch_pdf(link)), sent
        except Exception as error:
            return error, sent


# DOC-3 (Unit): the PDF is downloaded from the IP that was checked, with the real name in Host.
def test_fetch_pdf_connects_to_the_checked_ip():
    result, sent = fetch("https://example.com/rules.pdf")

    assert result == PDF
    assert sent[0].url.host == "93.184.216.34"
    assert sent[0].headers["host"] == "example.com"


# DOC-4 (Unit): private addresses, other ports and unknown names are refused before any request,
# and an unknown name gets the same error as a private address.
@pytest.mark.parametrize(
    "link",
    [
        "http://127.0.0.1/a.pdf",
        "http://qdrant/a.pdf",
        "http://metadata.example.com/latest/",
        "http://does-not-exist/a.pdf",
        "http://example.com:6333/a.pdf",
        "file:///etc/passwd",
    ],
)
def test_fetch_pdf_refuses_unsafe_links(link):
    result, sent = fetch(link)

    assert isinstance(result, UnsafeUrl)
    assert sent == []


def test_fetch_pdf_unknown_name_looks_like_a_private_address():
    unknown, _ = fetch("http://does-not-exist/a.pdf")
    private, _ = fetch("http://qdrant/a.pdf")

    assert str(unknown) == str(private) == "This address can't be reached"


# DOC-5 (Unit): a public link that redirects to an internal address is stopped at the redirect.
def test_fetch_pdf_checks_every_redirect():
    def website(request):
        return httpx.Response(302, headers={"Location": "http://qdrant:80/collections"})

    result, sent = fetch("https://example.com/rules.pdf", website)

    assert isinstance(result, UnsafeUrl)
    assert len(sent) == 1


def test_fetch_pdf_stops_after_three_redirects():
    def website(request):
        return httpx.Response(302, headers={"Location": "/again.pdf"})

    result, sent = fetch("https://example.com/rules.pdf", website)

    assert str(result) == "Too many redirects"
    assert len(sent) == 4


# DOC-6 (Unit): downloads that are too large, too slow or not a PDF are refused.
def test_fetch_pdf_refuses_large_files():
    with patch("app.safe_fetch.MAX_BYTES", 10):
        result, _ = fetch("https://example.com/big.pdf")

    assert str(result) == "The PDF is too large"


def test_fetch_pdf_refuses_slow_downloads():
    async def website(request):
        await asyncio.sleep(1)
        return httpx.Response(200, content=PDF)

    with patch("app.safe_fetch.MAX_SECONDS", 0.1):
        result, _ = fetch("https://example.com/slow.pdf", website)

    assert isinstance(result, TimeoutError)


def test_fetch_pdf_refuses_files_that_are_not_pdfs():
    result, _ = fetch(
        "https://example.com/page", lambda request: httpx.Response(200, text="<html>")
    )

    assert str(result) == "This link is not a PDF"

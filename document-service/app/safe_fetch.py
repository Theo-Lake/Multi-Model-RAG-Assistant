# Downloads a PDF from a link a user gave us, without letting the link reach our own services.
# Without these checks, a link like http://qdrant:6333/ would make our server open an internal
# service for the user (this is called SSRF).

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin

import httpx

MAX_BYTES = 20 * 1024 * 1024  # 20 MB
MAX_REDIRECTS = 3
MAX_SECONDS = 30


# Raised when a link is not allowed, so it can be told apart from other errors.
class UnsafeUrl(ValueError):
    pass


# Checks that a link is safe to open and returns the public IP it points to.
async def resolve_public_ip(url):
    # Only http and https, and no "user:password@" in the link.
    if url.scheme not in ("http", "https") or not url.host or url.userinfo:
        raise UnsafeUrl("Only plain http(s) links are allowed")
    # Only the normal web ports: 80 for HTTP and 443 for HTTPS.
    # Our internal services use other ports, such as 6333 for Qdrant.
    if url.port not in (None, 80, 443):
        raise UnsafeUrl("Only ports 80 and 443 are allowed")

    # Ask DNS which IPs the name points to. Only IPv4, so there are no IPv6 forms to check.
    # A name that doesn't exist (gaierror) or can't be looked up (UnicodeError) gets the same
    # error as a private address, so nobody can find out which internal names exist.
    try:
        found = await asyncio.get_running_loop().getaddrinfo(
            url.host, url.port or 443, family=socket.AF_INET, type=socket.SOCK_STREAM
        )
    except (socket.gaierror, UnicodeError):
        raise UnsafeUrl("This address can't be reached") from None
    # Each DNS answer is a tuple. entry[4][0] is the IP in it, as text.
    ips = [ipaddress.ip_address(entry[4][0]) for entry in found]
    # Every IP must be on the public internet. This blocks 127.0.0.1 (this machine),
    # 172.x (Docker containers) and 169.254.x (cloud secrets), however the link writes them.
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise UnsafeUrl("This address can't be reached")
    return str(ips[0])


# Downloads the PDF at a link and returns its bytes. Every address is checked before we connect.
async def fetch_pdf(link):
    # The whole download, redirects included, must finish within 30 seconds.
    async with asyncio.timeout(MAX_SECONDS):
        # "with" sets things up at the start and cleans up at the end, even after an error.
        # follow_redirects=False: we follow redirects ourselves, so each new address is checked.
        # trust_env=False: ignore proxy settings from environment variables.
        # timeout=10.0: limit for each step, such as connecting or waiting for data.
        async with httpx.AsyncClient(
            follow_redirects=False, trust_env=False, timeout=10.0
        ) as client:
            # At most 4 requests: the first one and up to 3 redirects.
            for _ in range(MAX_REDIRECTS + 1):
                url = httpx.URL(link)
                ip = await resolve_public_ip(url)

                # Connect to the IP we checked, not the name, so DNS can't give a different
                # IP now. The Host header and sni_hostname still send the real name,
                # so the site and its HTTPS certificate work as normal.
                # stream: get the status and headers first, and read the body bit by bit.
                async with client.stream(
                    "GET",
                    url.copy_with(host=ip),
                    headers={"Host": url.host},
                    extensions={"sni_hostname": url.host},
                ) as response:
                    # A redirect: work out the new address and check it in the next round.
                    if response.has_redirect_location:
                        link = urljoin(link, response.headers["location"])
                        continue
                    # Stop on errors such as 404 or 500.
                    response.raise_for_status()

                    # Read the body piece by piece, and stop as soon as it is too large.
                    body = bytearray()
                    async for part in response.aiter_bytes():
                        body += part
                        if len(body) > MAX_BYTES:
                            raise ValueError("The PDF is too large")

                # Every PDF file starts with the bytes "%PDF".
                if not body.startswith(b"%PDF"):
                    raise ValueError("This link is not a PDF")
                return bytes(body)

    # We only get here if all 4 requests were redirects.
    raise UnsafeUrl("Too many redirects")

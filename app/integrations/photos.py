"""Downloads a product photo from an address that may come from a person's CSV."""
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

MAX_PHOTO = 25_000_000


def fetch(url: str) -> bytes:
    """https only, public addresses only, no redirects, capped size: a CSV must not reach this machine's network."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("not an https address")
    for *_, address in socket.getaddrinfo(parts.hostname, 443):
        if not ipaddress.ip_address(address[0]).is_global:
            raise ValueError("not a public address")
    data = b""
    with httpx.stream("GET", url, timeout=30) as r:
        r.raise_for_status()
        if r.status_code != 200:
            raise ValueError(f"HTTP {r.status_code}")
        for chunk in r.iter_bytes():
            data += chunk
            if len(data) > MAX_PHOTO:
                raise ValueError("photo is too large")
    return data

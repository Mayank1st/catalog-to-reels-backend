"""Downloads a product photo from an address that may come from a person's CSV."""
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

MAX_PHOTO_BYTES = 25_000_000


def fetch(url: str) -> bytes:
    """https only, public addresses only, no redirects, and not too large.

    Without these checks, a CSV could make this app read private pages of its own network.
    """
    _check_address(url)
    data = b""
    with httpx.stream("GET", url, timeout=30) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError(f"HTTP {response.status_code}")
        for chunk in response.iter_bytes():
            data += chunk
            if len(data) > MAX_PHOTO_BYTES:
                raise ValueError("photo is too large")
    return data


def _check_address(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("not an https address")
    for address_info in socket.getaddrinfo(parts.hostname, 443):
        socket_address = address_info[4]
        ip = ipaddress.ip_address(socket_address[0])
        if not ip.is_global:
            raise ValueError("not a public address")

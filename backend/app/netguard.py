"""Protects user-supplied URL fetching against SSRF (internal network access)."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from .config import get_settings
from .errors import BadInput


def validate_public_url(url: str) -> str:
    url = (url or "").strip()
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise BadInput("Only full http(s) URLs are allowed, e.g. https://oakcraft.in/collections/chairs")
    if len(url) > 2000:
        raise BadInput("URL too long.")
    if p.username or p.password:
        raise BadInput("URLs with embedded credentials are not allowed.")
    if get_settings().allow_private_fetch:
        return url
    host = p.hostname
    try:
        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80))
    except socket.gaierror:
        raise BadInput(f"Host cannot be resolved: {host}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
                or ip.is_unspecified):
            raise BadInput("URLs that point to private or internal network addresses are not allowed.")
    return url


def is_url_allowed(url: str) -> bool:
    try:
        validate_public_url(url)
        return True
    except BadInput:
        return False

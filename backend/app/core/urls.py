from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit


class UrlSafetyError(ValueError):
    """Raised when a URL cannot be safely captured."""


def normalize_url(raw_url: str) -> str:
    raw = raw_url.strip()
    if not raw:
        raise UrlSafetyError("Enter a website URL.")

    if "://" not in raw:
        raw = f"https://{raw}"

    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise UrlSafetyError("Only http and https URLs are supported.")
    if parsed.username or parsed.password:
        raise UrlSafetyError("URLs containing credentials are not supported.")
    if not parsed.hostname:
        raise UrlSafetyError("The URL must contain a hostname.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise UrlSafetyError("The URL contains an invalid port.") from exc
    if port is not None and not 1 <= port <= 65535:
        raise UrlSafetyError("The URL contains an invalid port.")

    host = parsed.hostname.lower().rstrip(".")
    if not host:
        raise UrlSafetyError("The URL must contain a hostname.")
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc,
            parsed.path or "/",
            parsed.query,
            "",
        )
    )


def _is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return ip.is_global and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


async def resolve_host(host: str, port: int) -> list[str]:
    try:
        direct = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        direct = None
    if direct is not None:
        return [str(direct)]

    loop = asyncio.get_running_loop()
    try:
        records = await loop.getaddrinfo(
            host,
            port,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise UrlSafetyError(
            f"Could not resolve the hostname “{host}”."
        ) from exc
    return sorted({record[4][0] for record in records})


async def validate_url(raw_url: str, *, allow_private: bool = False) -> str:
    normalized = normalize_url(raw_url)

    if allow_private:
        return normalized

    parsed = urlsplit(normalized)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise UrlSafetyError("Local and private network addresses are blocked.")

    addresses = await resolve_host(host, port)
    if not addresses:
        raise UrlSafetyError(f"Could not resolve the hostname “{host}”.")
    if any(not _is_public_ip(address) for address in addresses):
        raise UrlSafetyError("Local and private network addresses are blocked.")

    return normalized

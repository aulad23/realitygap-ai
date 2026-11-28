"""Sanitising of ingestion error messages before they are stored or returned to clients."""

import re

from app.core.logging import get_logger

logger = get_logger("app.sanitize")

UNSAFE_URL_PUBLIC_MESSAGE = "URL resolves to a non-public network address"
#: Messages (from the ingestion layer) that describe a *resolved* address, i.e. leak internal
#: network topology (the address a public-looking hostname resolved to).
_RESOLVED_ADDRESS_LEAK = re.compile(r"non-public address|resolver returned", re.IGNORECASE)
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def public_error_message(code: str, message: str) -> str:
    """Return a client-safe version of an ingestion error ``message``.

    ``unsafe_url`` failures caused by DNS resolution must not reveal the internal address the
    hostname resolved to; the original text is logged at DEBUG only.
    """
    if code != "unsafe_url":
        return message
    if _RESOLVED_ADDRESS_LEAK.search(message):
        logger.debug("unsafe_url_detail", extra={"detail": message})
        return UNSAFE_URL_PUBLIC_MESSAGE
    return _IPV4.sub("[address]", message)

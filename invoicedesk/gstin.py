"""GSTIN helpers: format check and the standard mod-36 check character.

This checks that a GSTIN is well formed. It does NOT check that the GSTIN is
registered or active; that needs the GST portal.
"""
from __future__ import annotations

import re

_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_FORMAT = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]$")


def checksum_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        factor = 1 if i % 2 == 0 else 2
        product = _CHARS.index(ch) * factor
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def make_gstin(state_code: str, pan: str, entity: str = "1") -> str:
    base = f"{state_code}{pan}{entity}Z"
    return base + checksum_char(base)


def normalize(value: str | None) -> str | None:
    if not value:
        return None
    return re.sub(r"[\s\-]", "", value).upper() or None


def is_valid_format(gstin: str | None) -> bool:
    g = normalize(gstin)
    return bool(g and _FORMAT.match(g))


def is_valid(gstin: str | None) -> bool:
    """Format plus check character."""
    g = normalize(gstin)
    if not g or not _FORMAT.match(g):
        return False
    try:
        return checksum_char(g[:14]) == g[14]
    except ValueError:
        return False


def state_code(gstin: str | None) -> str | None:
    g = normalize(gstin)
    return g[:2] if g and len(g) >= 2 and g[:2].isdigit() else None

"""DPDP PII masking helpers for dashboard read responses."""

from __future__ import annotations


def mask_phone(phone: str | None, *, enabled: bool = True) -> str | None:
    if not phone or not enabled:
        return phone
    stripped = phone.strip()
    if len(stripped) <= 4:
        return "*" * len(stripped)
    prefix = stripped[:3] if stripped.startswith("+91") and len(stripped) > 7 else ""
    visible_tail = stripped[-4:]
    masked_count = max(2, len(stripped) - len(prefix) - 4)
    return f"{prefix}{'*' * masked_count}{visible_tail}"


def mask_address(address: str | None, *, enabled: bool = True) -> str | None:
    if not address or not enabled:
        return address
    return "[redacted — toggle unmask PII to view]"

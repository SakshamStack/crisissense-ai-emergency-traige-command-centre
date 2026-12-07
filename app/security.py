"""Security utilities: PII masking and prompt-injection defense."""

import re

# Order matters: mask emails and 12-digit Aadhaar-like IDs before 10-digit phone numbers
# so 12-digit numbers are never partially matched as 10-digit phones.
_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)

_AADHAAR_RE = re.compile(
    r"(?<!\d)(?:\d{4}[\s-]\d{4}[\s-]\d{4}|\d{12})(?!\d)"
)

_INDIAN_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+91[\s-]?(?:\d{5}[\s-]?\d{5}|\d{10})|(?:(?:91|0)[\s-]?)?[6-9]\d{4}[\s-]?\d{5})(?!\d)"
)

_TAG_BREAKOUT_RE = re.compile(r"</?\s*raw_citizen_message\s*>", re.IGNORECASE)

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?(?:previous|prior|system)\s+instructions", re.IGNORECASE),
    re.compile(r"system\s+prompt", re.IGNORECASE),
    re.compile(r"\boverride\b.*\b(urgency|priority|schema|instructions|rules)\b", re.IGNORECASE),
    re.compile(r"\bset\s+(?:urgency|confidence|location|needs_human_verification)\s+to\b", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(?:in\s+)?(?:developer|admin|jailbreak)\s+mode", re.IGNORECASE),
    re.compile(r"</?\s*raw_citizen_message\s*>", re.IGNORECASE),
)


def mask_pii(text: str) -> str:
    """Mask email addresses, 12-digit Aadhaar-like numbers, and Indian phone numbers.

    This must be applied before storing, logging, or returning citizen text to the UI.
    """
    if not text:
        return ""
    masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    masked = _AADHAAR_RE.sub("[REDACTED_AADHAAR]", masked)
    masked = _INDIAN_PHONE_RE.sub("[REDACTED_PHONE]", masked)
    return masked


def detect_prompt_injection(text: str) -> bool:
    """Detect obvious prompt-injection patterns in citizen text for verification flagging."""
    if not text:
        return False
    return any(pattern.search(text) for pattern in _INJECTION_PATTERNS)


def wrap_untrusted_message(masked_text: str) -> str:
    """Wrap masked citizen text in <raw_citizen_message> XML tags safely.

    Neutralizes any embedded <raw_citizen_message> or </raw_citizen_message> tags so
    untrusted text cannot break out of the delimiter boundary.
    """
    safe_inner = _TAG_BREAKOUT_RE.sub(
        lambda match: match.group(0).replace("<", "&lt;").replace(">", "&gt;"),
        masked_text,
    )
    return f"<raw_citizen_message>\n{safe_inner}\n</raw_citizen_message>"

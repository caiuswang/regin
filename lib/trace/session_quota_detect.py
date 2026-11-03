"""Provider quota messages parsed without consulting presentation markup."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_LIMIT = {
    'claude': re.compile(r"you['’]ve hit your (?:(5-hour|weekly|monthly) )?(?:usage )?limit", re.I),
    'kimi': re.compile(r"you['’]ve reached your (?:(5-hour|weekly \(7-day\)|monthly) )?(?:usage )?limit", re.I),
}


def parse_reset(text: str, detected_at: str) -> tuple[str | None, str | None]:
    if re.search(r'\bon\s+(?:[A-Za-z]+|\d)|\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b|\d{4}-\d{2}-\d{2}', text, re.I):
        return None, None
    zone = re.search(r'\b([A-Za-z_+-]+/[A-Za-z_+-]+(?:/[A-Za-z_+-]+)?)\b', text)
    clock = re.search(r'resets?(?:\s+at|\s*[:·])?\s*(\d{1,2})(?::(\d{2}))?\s*(AM|PM)?', text, re.I)
    if not zone or not clock:
        return None, None
    try:
        tz = ZoneInfo(zone[1])
        origin = datetime.fromisoformat(detected_at.replace('Z', '+00:00'))
        if origin.tzinfo is None:
            return None, None
        hour, minute = int(clock[1]), int(clock[2] or 0)
        if clock[3]:
            if not 1 <= hour <= 12:
                return None, None
            hour = hour % 12 + (12 if clock[3].lower() == 'pm' else 0)
        local = origin.astimezone(tz)
        target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= local:
            target += timedelta(days=1)
        return target.astimezone(timezone.utc).isoformat(), zone[1]
    except (ValueError, ZoneInfoNotFoundError):
        return None, None


def classify(provider: str | None, text: str, detected_at: str) -> dict | None:
    pattern = _LIMIT.get(provider or '')
    match = pattern.search(text) if pattern else None
    if not match:
        return None
    kind = {'5-hour': 'five_hour', 'weekly': 'weekly',
            'weekly (7-day)': 'weekly', 'monthly': 'monthly'}.get(
                (match[1] or '').lower(), 'other')
    reset_at, zone = parse_reset(text, detected_at)
    return dict(limit_kind=kind, reset_at=reset_at, reset_timezone=zone)

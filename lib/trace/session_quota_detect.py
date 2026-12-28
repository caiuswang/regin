"""Provider quota messages parsed without consulting presentation markup."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_LIMIT = {
    'agy': re.compile(
        r'\b(?:quota[ _-](?:exhausted|exceeded)|too many requests)\b'
        r'|\brate[ _-]limit(?:ed|[ _-](?:exceeded|reached|error))\b'
        r'|\b(?:http(?:/\d(?:\.\d)?)?|status(?: code)?|code|error)["\s:=]+429\b'
        r'|^\s*429(?=\s*(?:$|[:/-]|resets?\b|retry\b))',
        re.I,
    ),
    'claude': re.compile(r"you['’]ve hit your (?:(5-hour|weekly|monthly) )?(?:usage )?limit", re.I),
    'kimi': re.compile(r"you['’]ve reached your (?:(5-hour|weekly \(7-day\)|monthly) )?(?:usage )?limit", re.I),
}


def _reset_hour(clock: re.Match[str]) -> int:
    hour = int(clock[1])
    if not clock[3]:
        return hour
    if not 1 <= hour <= 12:
        raise ValueError('Invalid 12-hour clock')
    return hour % 12 + (12 if clock[3].lower() == 'pm' else 0)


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
        hour, minute = _reset_hour(clock), int(clock[2] or 0)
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
                match[1].lower() if match.lastindex else '', 'other')
    reset_at, zone = parse_reset(text, detected_at)
    return dict(limit_kind=kind, reset_at=reset_at, reset_timezone=zone)

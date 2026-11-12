import re
from calendar import monthrange
from datetime import datetime, timedelta, timezone


_DURATION = {
    "detik": "seconds", "second": "seconds",
    "menit": "minutes", "minute": "minutes",
    "jam": "hours", "hour": "hours",
    "hari": "days", "day": "days",
    "minggu": "weeks", "week": "weeks",
}
_MONTHS = {"bulan": 1, "month": 1, "tahun": 12, "year": 12}
_RELATIVE = re.compile(
    r"(?:(\d{1,4}|a|an|one)\s+|se)"
    r"(detik|second|menit|minute|jam|hour|hari|day|minggu|week|bulan|month|tahun|year)s?"
    r"\s+(?:lalu|ago)"
)


def _iso_date(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.strip())
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def parse_review_date(label: str, scraped_at: str | None) -> datetime:
    """Use ISO dates as given and anchor relative dates to the capture time."""
    try:
        return _iso_date(label).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass

    relative = " ".join(label.casefold().split())
    match = _RELATIVE.fullmatch(relative)
    if relative not in {"baru saja", "just now"} and not match:
        # An edited label gives the time of the edit and leaves publication unknown.
        raise ValueError("Review publication date is unavailable")
    if not scraped_at:
        raise ValueError("A relative review date requires scraped_at")

    try:
        anchor = _iso_date(scraped_at)
        if match is None:
            return anchor.astimezone(timezone.utc)

        amount, unit = match.groups()
        count = int(amount) if amount and amount.isdecimal() else 1
        if unit in _MONTHS:
            year, month_index = divmod(
                anchor.year * 12 + anchor.month - 1 - count * _MONTHS[unit], 12,
            )
            month = month_index + 1
            day = min(anchor.day, monthrange(year, month)[1])
            parsed = anchor.replace(year=year, month=month, day=day)
        else:
            parsed = anchor - timedelta(**{_DURATION[unit]: count})
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError) as error:
        raise ValueError("Review publication date is out of range") from error

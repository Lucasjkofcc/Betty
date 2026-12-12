import re
import unicodedata
from datetime import datetime, time, timedelta


_COMMAND_PREFIX = re.compile(
    r"^\s*(?:betty[, ]+)?(?:me\s+)?(?:lembra(?:r)?|lembre)\s+",
    re.IGNORECASE,
)
_RELATIVE = re.compile(
    r"\bdaqui\s+a\s+(\d+)\s+(minutos?|horas?)\b",
    re.IGNORECASE,
)
_DATE = re.compile(r"\b(amanha|hoje)\b", re.IGNORECASE)
_CLOCK = re.compile(r"^\s*(?:as\s+)?(\d{1,2})(?::|h)(\d{2})?\b", re.IGNORECASE)


def _normalize(value: str) -> str:
    return (
        unicodedata.normalize("NFD", value.casefold())
        .encode("ascii", "ignore")
        .decode("ascii")
    )


def _description(value: str) -> str:
    value = value.strip(" \t,.:;-")
    value = re.sub(r"^(?:(?:de|para|que)\s+)+", "", value, flags=re.IGNORECASE)
    return value.strip()


def parse_simple_reminder(
    text: str,
    *,
    now: datetime | None = None,
) -> dict[str, str] | None:
    """Parse common Portuguese relative and local-calendar reminder expressions."""
    cleaned = _COMMAND_PREFIX.sub("", text.strip(), count=1)
    normalized = _normalize(cleaned)
    # Preserve the caller-provided timezone.  Converting it to the machine's
    # timezone here changes explicit calendar times when the runner uses UTC.
    current = datetime.now().astimezone() if now is None else now

    relative = _RELATIVE.search(normalized)
    if relative:
        try:
            amount = int(relative.group(1))
            unit = relative.group(2)
            if amount <= 0:
                return None
            delta = (
                timedelta(minutes=amount)
                if unit.startswith("minuto")
                else timedelta(hours=amount)
            )
            due = datetime.fromtimestamp(
                current.timestamp() + delta.total_seconds()
            ).astimezone()
        except (OverflowError, OSError, ValueError):
            return None
        description = _description(cleaned[relative.end():])
    else:
        date_match = _DATE.search(normalized)
        if not date_match:
            return None
        date_word = date_match.group(1)
        date_offset = 1 if date_word == "amanha" else 0
        target_date = (current + timedelta(days=date_offset)).date()
        rest = normalized[date_match.end():]
        clock = _CLOCK.match(rest)
        if clock:
            hour = int(clock.group(1))
            minute = int(clock.group(2) or 0)
            if hour > 23 or minute > 59:
                return None
            clock_end = date_match.end() + clock.end()
        else:
            hour, minute = 9, 0
            clock_end = date_match.end()
        local_naive = datetime.combine(target_date, time(hour, minute))
        # Interpret calendar times in the timezone supplied by the caller.
        # astimezone() without an argument would use the machine's timezone,
        # which can differ from the user's local timezone in CI or services.
        due = local_naive.replace(tzinfo=current.tzinfo)
        description = _description(cleaned[clock_end:])

    if not description:
        return None
    return {
        "due_at": due.isoformat(timespec="minutes"),
        "recurrence": "once",
        "title": description,
    }

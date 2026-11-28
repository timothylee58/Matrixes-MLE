"""Pure parsing. Recover known source variants, reject ambiguous records."""

import json
import re
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from .models import Event


class Rejected(ValueError):
    pass


def clean(value):
    if isinstance(value, str):
        return re.sub(r"[\x00-\x1f\x7f\ud800-\udfff]", " ", value).strip()
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


def parse(raw: bytes) -> Event:
    try:
        value = clean(json.loads(raw.decode("utf-8"), strict=False))
        if not isinstance(value, dict):
            raise ValueError("payload must be an object")
        identifier = value.get("registrationNumber")
        if type(identifier) is int and 0 <= identifier <= 999999:
            identifier = f"SYN-{identifier:06d}"
        if isinstance(identifier, str):
            identifier = identifier.upper()
        value["registrationNumber"] = identifier
        stamp = value.get("updatedAt")
        if type(stamp) in (int, float) and 1_000_000_000_000 <= stamp < 10_000_000_000_000:
            stamp = datetime.fromtimestamp(stamp / 1000, UTC)
        elif isinstance(stamp, str):
            stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        else:
            raise ValueError("updatedAt must be ISO datetime or Unix milliseconds")
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=ZoneInfo("Asia/Kuala_Lumpur"))
        value["updatedAt"] = stamp.astimezone(UTC)
        if value.get("type") == "company-upserted" and not isinstance(value.get("data"), dict):
            raise ValueError("upsert requires data")
        if isinstance(value.get("data"), dict) and value["data"].get("natureOfBusiness") is None:
            value["data"]["natureOfBusiness"] = ""
        return Event.model_validate(value)
    except (ValueError, TypeError, OverflowError, ValidationError) as exc:
        raise Rejected(str(exc)) from exc

import json
from datetime import UTC

import pytest

from similar.embedder import HashEmbedder, validate
from similar.parsing import Rejected, parse


def body(**overrides):
    event = dict(
        type="company-upserted",
        registrationNumber="SYN-000001",
        updatedAt="2026-08-14T09:00:00+08:00",
        data=dict(companyName="Cafe", natureOfBusiness="Coffee and bakery"),
    )
    event.update(overrides)
    return json.dumps(event).encode()


@pytest.mark.parametrize(
    "raw",
    [
        b"{broken",
        b"[]",
        b"null",
        b"\xff",
        b"{}",
        body(updatedAt=None),
        body(data=None),
        body(registrationNumber=True),
        body(type="unknown"),
    ],
)
def test_reject(raw):
    with pytest.raises(Rejected):
        parse(raw)


@pytest.mark.parametrize("identifier", [1, "syn-000001", " SYN-000001 "])
def test_id_normalization(identifier):
    assert parse(body(registrationNumber=identifier)).registrationNumber == "SYN-000001"


def test_timezone_and_control_characters():
    aware = parse(body())
    naive = parse(body(updatedAt="2026-08-14T09:00:00"))
    assert aware.updatedAt == naive.updatedAt
    assert aware.updatedAt.tzinfo == UTC
    raw = body().replace(b"Cafe", b"Ca\x00fe")
    assert parse(raw).data.companyName == "Ca fe"


def test_milliseconds_and_nullable_description():
    event = parse(
        body(updatedAt=1786671038000, data={"companyName": "Cafe", "natureOfBusiness": None})
    )
    assert event.updatedAt.year == 2026
    assert event.data.natureOfBusiness == ""
    assert parse(body(type="company-struck-off", data=None)).data is None


def test_hash_is_normalized_and_deterministic():
    model = HashEmbedder()
    a = model.embed("coffee bakery")
    assert a == model.embed("COFFEE bakery")
    assert len(a) == 384
    assert sum(v * v for v in a) == pytest.approx(1)
    assert model.embed("") is None
    with pytest.raises(ValueError):
        validate([float("nan")] * 384)


def test_surrogate_characters_are_sanitized():
    assert parse(body(data={"companyName": "Bad\ud800name"})).data.companyName == "Bad name"

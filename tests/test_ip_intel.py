from datetime import date, timedelta
from pathlib import Path

import yaml

from wikiguard.enrich.ip_intel import IpRangeIndex


def _index(tmp_path: Path, entries: list[dict]) -> IpRangeIndex:
    p = tmp_path / "ranges.yaml"
    p.write_text(yaml.safe_dump({"ranges": entries}))
    return IpRangeIndex.load(p)


def test_matches_v4_range(tmp_path):
    idx = _index(
        tmp_path,
        [{"cidr": "143.231.0.0/16", "org": "US House", "last_verified": date.today()}],
    )
    hit = idx.lookup("143.231.250.10")
    assert hit and hit.org == "US House"
    assert hit.confidence == "verified"


def test_misses_outside_range(tmp_path):
    idx = _index(
        tmp_path,
        [{"cidr": "143.231.0.0/16", "org": "US House", "last_verified": date.today()}],
    )
    assert idx.lookup("8.8.8.8") is None


def test_stale_when_verified_too_old(tmp_path):
    old = date.today() - timedelta(days=400)
    idx = _index(
        tmp_path,
        [{"cidr": "10.0.0.0/8", "org": "Example", "last_verified": old}],
    )
    hit = idx.lookup("10.1.2.3")
    assert hit and hit.confidence == "stale"


def test_invalid_ip_returns_none(tmp_path):
    idx = _index(
        tmp_path,
        [{"cidr": "10.0.0.0/8", "org": "Example", "last_verified": date.today()}],
    )
    assert idx.lookup("not-an-ip") is None

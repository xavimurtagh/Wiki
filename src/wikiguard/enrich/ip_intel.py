"""Map anonymous editor IPs to organizational ranges.

The curated YAML at config/org_ip_ranges.yaml is the primary signal — entries
have a `last_verified` date and are downweighted after 180 days. We do NOT
perform live whois by default; whois data is rate-limited, occasionally
contradictory, and inferring real identities from IPs is a defamation risk.
Live whois is opt-in for offline investigation.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

CONFIG_PATH = Path("config/org_ip_ranges.yaml")
FRESH_WINDOW = timedelta(days=180)


@dataclass
class IpHit:
    org: str
    confidence: str  # 'verified', 'stale', 'whois'
    cidr: str


class IpRangeIndex:
    """In-memory CIDR -> org map.

    Linear scan is fine; the curated list is small (low thousands of CIDRs
    even with US Congress + known PR firms + a handful of state ranges).
    """

    def __init__(self, entries: list[dict]) -> None:
        self._v4: list[tuple[ipaddress.IPv4Network, IpHit, date | None]] = []
        self._v6: list[tuple[ipaddress.IPv6Network, IpHit, date | None]] = []
        for e in entries:
            cidr = e["cidr"]
            org = e["org"]
            verified_raw = e.get("last_verified")
            verified = (
                verified_raw if isinstance(verified_raw, date) else
                datetime.fromisoformat(str(verified_raw)).date()
                if verified_raw else None
            )
            try:
                net = ipaddress.ip_network(cidr, strict=False)
            except ValueError:
                continue
            hit = IpHit(org=org, confidence="verified", cidr=cidr)
            tup = (net, hit, verified)
            if isinstance(net, ipaddress.IPv4Network):
                self._v4.append(tup)  # type: ignore[arg-type]
            else:
                self._v6.append(tup)  # type: ignore[arg-type]

    @classmethod
    def load(cls, path: Path | str = CONFIG_PATH) -> IpRangeIndex:
        p = Path(path)
        if not p.exists():
            return cls([])
        data = yaml.safe_load(p.read_text()) or {}
        return cls(data.get("ranges", []))

    def lookup(self, ip: str) -> IpHit | None:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return None
        today = date.today()
        ranges = self._v4 if isinstance(addr, ipaddress.IPv4Address) else self._v6
        for net, hit, verified in ranges:
            if addr in net:
                confidence = "verified"
                if verified is None or (today - verified) > FRESH_WINDOW:
                    confidence = "stale"
                return IpHit(org=hit.org, confidence=confidence, cidr=hit.cidr)
        return None

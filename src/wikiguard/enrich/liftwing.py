"""Lift Wing (successor to ORES) ML scores.

We query three models when available:
  - revertrisk-language-agnostic: probability the edit will be reverted.
  - damaging (enwiki): probability the edit is damaging.
  - goodfaith (enwiki): probability the edit was made in good faith.

The 'damaging' and 'goodfaith' enwiki models were migrated from ORES; they
remain available behind Lift Wing as of 2026 but the legacy revertrisk model
is the most reliable cross-wiki signal.

Returns None for any score where the request fails — Lift Wing should never
hard-block our pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from .. import USER_AGENT

BASE = "https://api.wikimedia.org/service/lw/inference/v1/models"

ENDPOINTS = {
    "revertrisk": f"{BASE}/revertrisk-language-agnostic:predict",
    "damaging": f"{BASE}/enwiki-damaging:predict",
    "goodfaith": f"{BASE}/enwiki-goodfaith:predict",
}


@dataclass
class LiftWingScores:
    damaging: float | None = None
    goodfaith: float | None = None
    revertrisk: float | None = None


def _score(client: httpx.Client, name: str, rev_id: int) -> float | None:
    try:
        url = ENDPOINTS[name]
        resp = client.post(url, json={"rev_id": rev_id, "lang": "en"})
        if resp.status_code != 200:
            return None
        data = resp.json()
    except httpx.HTTPError:
        return None
    # Schema differs slightly between models. Try the common shapes.
    try:
        out = data["output"]
        if "probabilities" in out:  # legacy enwiki shape
            probs = out["probabilities"]
            return probs.get("true", probs.get("True"))
        # revertrisk shape
        return out.get("probability", out.get("score"))
    except (KeyError, TypeError):
        return None


def fetch(rev_id: int) -> LiftWingScores:
    headers = {"User-Agent": USER_AGENT, "Content-Type": "application/json"}
    with httpx.Client(timeout=15.0, headers=headers) as client:
        return LiftWingScores(
            damaging=_score(client, "damaging", rev_id),
            goodfaith=_score(client, "goodfaith", rev_id),
            revertrisk=_score(client, "revertrisk", rev_id),
        )

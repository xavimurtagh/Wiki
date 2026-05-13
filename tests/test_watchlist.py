from pathlib import Path

from wikiguard.ingest.watchlist import Watchlist, canonical


def test_canonical_handles_underscores_and_case():
    assert canonical("elon_musk") == "Elon musk"
    assert canonical("Theranos") == "Theranos"
    assert canonical(" GPU  ") == "GPU"


def test_load_and_membership(tmp_path: Path):
    p = tmp_path / "wl.yaml"
    p.write_text(
        "buckets:\n  corporations:\n    - Theranos\n    - Wirecard\n"
        "  blps:\n    - Elon Musk\n"
    )
    wl = Watchlist.load(p)
    assert "Theranos" in wl
    assert "theranos" in wl  # case-insensitive via canonical
    assert "Elon_Musk" in wl  # underscore normalized
    assert "Random Article" not in wl
    assert len(wl) == 3

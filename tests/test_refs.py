from wikiguard.enrich.refs import analyze


def test_no_refs():
    d = analyze("plain prose", "plain prose with edits")
    assert d.refs_before == 0 and d.refs_after == 0
    assert d.named_removed == []


def test_unnamed_ref_removed():
    removed = "This is a claim.<ref>Source</ref>"
    added = "This is a claim."
    d = analyze(removed, added)
    assert d.refs_before == 1
    assert d.refs_after == 0
    assert d.net_refs_removed == 1


def test_named_ref_removed():
    removed = 'Claim.<ref name="nyt2024">NYT</ref> More.<ref name="bbc">BBC</ref>'
    added = "Claim. More."
    d = analyze(removed, added)
    assert d.refs_before == 2
    assert d.refs_after == 0
    assert set(d.named_removed) == {"nyt2024", "bbc"}


def test_ref_rephrase_keeps_signal_low():
    # Same ref appears in both — net change zero.
    removed = 'X said something.<ref name="a">A</ref>'
    added = 'X stated something.<ref name="a">A</ref>'
    d = analyze(removed, added)
    assert d.refs_before == 1
    assert d.refs_after == 1
    assert d.net_refs_removed == 0
    assert d.named_removed == []

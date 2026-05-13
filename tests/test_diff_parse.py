from wikiguard.enrich.diff import parse_diff_html

DIFF_HTML = """
<table>
  <tr>
    <td class="diff-marker">-</td>
    <td class="diff-deletedline"><div><del class="diffchange">The CEO was indicted on fraud charges.&lt;ref&gt;NYT&lt;/ref&gt;</del></div></td>
    <td class="diff-marker">+</td>
    <td class="diff-addedline"><div></div></td>
  </tr>
  <tr>
    <td class="diff-marker">-</td>
    <td class="diff-deletedline"><div><del>controversial</del></div></td>
    <td class="diff-marker">+</td>
    <td class="diff-addedline"><div><ins>noted</ins></div></td>
  </tr>
</table>
"""


def test_parse_extracts_removed_and_added():
    removed, added = parse_diff_html(DIFF_HTML)
    assert "fraud charges" in removed
    assert "<ref>NYT</ref>" in removed
    assert "controversial" in removed
    assert "noted" in added


def test_parse_empty_html():
    removed, added = parse_diff_html("")
    assert removed == "" and added == ""

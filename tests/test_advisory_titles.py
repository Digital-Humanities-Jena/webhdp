import hashlib
import json

import pytest

from services.advisory_mapping import map_record
from services.advisory_titles import figshare_title


@pytest.mark.parametrize(("source", "expected"), [
    ("A < 3 and B > 2", "A < 3 and B > 2"),
    ("<p>Fossil <i>Calamites</i> from Mars</p><p>Part II</p>", "Fossil Calamites from Mars Part II"),
    ("pre<b>fix</b><br/>Next &amp; final", "prefix Next & final"),
    ("Co<sub>2</sub> and x<sup>2</sup> &#x2260; 0", "Co₂ and x² ≠ 0"),
    ("&alpha;&nbsp;&#946; &lt; 4", "α\u00a0β < 4"),
    ("AT&T and 3 < 4", "AT&T and 3 < 4"),
])
def test_plain_title_preserves_words_and_symbols(source, expected):
    assert figshare_title(source) == expected


@pytest.mark.parametrize("source", ["A<sub>ph</sub>", "Fig. <img alt='lost'>", "A<math>x</math>", "<a href='url'>name</a>",
                                   "<p lang='de'>Titel</p>", "<b>unfinished", "<i>A</b>", "&unrecognized;", "A&#0;B"])
def test_semantically_unrepresentable_markup_is_held(source):
    with pytest.raises(ValueError):
        figshare_title(source)


def test_a_registered_cell_must_contain_exact_raw_or_projected_public_title():
    raw = "<p>A <i>scientific</i> title</p>"
    body = json.dumps({"id": 19, "is_public": True, "title": raw}).encode()
    src = [{"provider": "figshare", "id_column": "ID", "bindings": {"mods.title": "Title"}}]
    for cell in (raw, "A scientific title", "<div>A scientific title</div>"):
        field = map_record(["ID","Title"],["19",cell],["mods"],src,lookup=lambda *_:body)["profiles"]["mods"]["fields"]["title"]
        if cell.startswith("<div>"):
            assert field["status"] == "held"
        else:
            assert field["value"] == "A scientific title" and field["evidence"]["projection"] == "figshare_plain_title_v1"
            assert field["evidence"]["source_value_sha256"] == hashlib.sha256(json.dumps(raw).encode()).hexdigest()

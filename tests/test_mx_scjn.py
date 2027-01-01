import io
import zipfile

import pytest

from scripts.mx_scjn import docx_text, ids


def test_scjn_ids():
    assert ids({"ids": [1, "2"]}) == ["1", "2"]
    with pytest.raises(ValueError):
        ids({"error": "blocked"})


def test_docx():
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Public text</w:t></w:r></w:p></w:body></w:document>',
        )
    assert docx_text(raw.getvalue()) == "Public text"

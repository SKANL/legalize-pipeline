import pytest

from legalize.fetcher.mx.publish import restore, split, split_large_files


def test_lossless_large_document(tmp_path):
    original = tmp_path / "law.pdf"
    data = b"%PDF-document" * 31
    original.write_bytes(data)
    directory = split(original, 40)
    assert not original.exists()
    assert all(p.stat().st_size <= 40 for p in directory.glob("*.part"))
    assert split_large_files(tmp_path, 40) == []
    restore(directory, original)
    assert original.read_bytes() == data


def test_corruption_rejected(tmp_path):
    original = tmp_path / "law.pdf"
    original.write_bytes(b"123456789")
    directory = split(original, 4)
    (directory / "000001.part").write_bytes(b"0000")
    with pytest.raises(ValueError, match="Corrupt chunk"):
        restore(directory, original)
    assert not original.exists()

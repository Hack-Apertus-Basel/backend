from invoice_triage.cachefile import read_cache, write_cache


def test_roundtrip_utf8(tmp_path):
    p = tmp_path / "a.json"
    write_cache(p, {"t": "Zürich ）"})
    assert read_cache(p) == {"t": "Zürich ）"}
    assert list(tmp_path.iterdir()) == [p]


def test_damaged_file_is_a_miss(tmp_path):
    p = tmp_path / "a.json"
    p.write_bytes('{"t": "Gen\xe8ve \xb7"}'.encode("cp1252"))
    assert read_cache(p) is None
    (tmp_path / "b.json").write_text('{"t": ', encoding="utf-8")
    assert read_cache(tmp_path / "b.json") is None
    assert read_cache(tmp_path / "missing.json") is None

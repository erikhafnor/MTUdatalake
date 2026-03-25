import pytest
from questdb_writer import QuestDBWriter

def test_format_ilp_line_basic():
    writer = QuestDBWriter(host="localhost", port=9009, connect=False)
    line = writer.format_ilp_line(
        measurement="test_table",
        tags={"device": "abc"},
        fields={"value": "42", "label": "temp"},
        timestamp=1000000000
    )
    assert line.startswith("test_table,device=abc ")
    assert line.endswith(" 1000000000\n")
    assert 'value="42"' in line
    assert 'label="temp"' in line

def test_format_ilp_line_skips_none_and_empty_fields():
    writer = QuestDBWriter(host="localhost", port=9009, connect=False)
    line = writer.format_ilp_line(
        measurement="test_table",
        tags={"device": "abc"},
        fields={"value": "42", "empty": "", "nothing": None, "label": "ok"},
        timestamp=1000000000
    )
    assert 'empty=' not in line
    assert 'nothing=' not in line
    assert 'value="42"' in line
    assert 'label="ok"' in line

def test_format_ilp_line_boolean_fields():
    writer = QuestDBWriter(host="localhost", port=9009, connect=False)
    line = writer.format_ilp_line(
        measurement="test_table",
        tags={"id": "1"},
        fields={"flag_on": True, "flag_off": False},
        timestamp=None
    )
    assert "flag_on=t" in line
    assert "flag_off=f" in line

def test_format_ilp_line_escapes_quotes_in_strings():
    writer = QuestDBWriter(host="localhost", port=9009, connect=False)
    line = writer.format_ilp_line(
        measurement="test_table",
        tags={"id": "1"},
        fields={"desc": 'has "quotes" inside'},
        timestamp=None
    )
    assert r'desc="has \"quotes\" inside"' in line

def test_format_ilp_line_raises_on_empty_fields():
    writer = QuestDBWriter(host="localhost", port=9009, connect=False)
    with pytest.raises(ValueError, match="No valid fields"):
        writer.format_ilp_line(
            measurement="test_table",
            tags={"id": "1"},
            fields={"empty": "", "nothing": None},
            timestamp=None
        )

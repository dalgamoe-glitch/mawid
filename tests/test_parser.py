from pathlib import Path

import pytest

from mawid.parser import ParseError, parse_business_file

EXAMPLE = Path(__file__).parent.parent / "businesses" / "city-dental.md"


def test_parses_the_spec_example_file():
    data, body = parse_business_file(EXAMPLE.read_text(encoding="utf-8"))
    assert data["slug"] == "city-dental"
    assert data["name_ar"] == "عيادة سيتي لطب الأسنان"
    assert len(data["services"]) == 5
    assert data["hours"]["fri"] == []
    assert "# About" in body
    assert "# Notes for the assistant" in body
    assert not body.startswith("\n")


def test_missing_frontmatter_delimiter_raises():
    with pytest.raises(ParseError):
        parse_business_file("no front matter here")


def test_frontmatter_must_be_a_mapping():
    with pytest.raises(ParseError):
        parse_business_file("---\n- just\n- a\n- list\n---\nbody")


def test_invalid_yaml_raises_parse_error():
    with pytest.raises(ParseError):
        parse_business_file("---\nkey: [unterminated\n---\nbody")

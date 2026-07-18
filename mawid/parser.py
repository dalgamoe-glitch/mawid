"""Split a Business File into YAML front matter + Markdown body (§5)."""
import re

import yaml

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.DOTALL)


class ParseError(Exception):
    pass


def parse_business_file(text: str) -> tuple[dict, str]:
    """Return (front_matter_dict, body_markdown)."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        raise ParseError("file must start with '---' YAML front matter, closed by a '---' line")
    fm_text, body = m.groups()
    try:
        data = yaml.safe_load(fm_text)
    except yaml.YAMLError as e:
        raise ParseError(f"invalid YAML front matter: {e}") from e
    if not isinstance(data, dict):
        raise ParseError("front matter must be a YAML mapping")
    return data, body.strip("\n")

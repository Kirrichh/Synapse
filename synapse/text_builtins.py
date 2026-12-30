"""Pure text operations shared by the tree interpreter and CVM."""
import re


def split(text: str, separator: str) -> list[str]:
    if not isinstance(text, str) or not isinstance(separator, str):
        raise TypeError("split expects two strings")
    return list(text) if separator == "" else str.split(text, separator)


def join(separator: str | list[str], items: list[str] | str) -> str:
    if isinstance(separator, list) and isinstance(items, str):
        separator, items = items, separator
    if not isinstance(separator, str) or not isinstance(items, list):
        raise TypeError("join expects a list of strings")
    return str.join(separator, items)


def substring(text: str, start: int, end: int | None = None) -> str:
    if not isinstance(text, str) or type(start) is not int or (end is not None and type(end) is not int):
        raise TypeError("substring expects a string and integer bounds")
    return text[start:end]


def _choice(text, variants, *, extract):
    if not isinstance(text, str) or not isinstance(variants, list):
        raise TypeError("expected text and a list of choices")
    if not variants or any(not isinstance(v, str) or not v or v != v.strip() for v in variants):
        raise ValueError("choices must be nonempty strings without outer whitespace")
    if len(set(variants)) != len(variants):
        raise ValueError("duplicate choice")
    value = text.strip()
    if value in variants:
        return value
    if extract:
        matches = [v for v in variants if re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", value)]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ValueError(f"ambiguous between {matches!r}")
    raise ValueError(f"matches none of {variants!r}")


TEXT_BUILTINS = {
    "split": split,
    "join": join,
    "find": lambda text, needle: str.find(text, needle),
    "contains": lambda text, needle: str.find(text, needle) >= 0,
    "replace": lambda text, old, new: str.replace(text, old, new),
    "strip": lambda text: str.strip(text),
    "upper": str.upper,
    "lower": str.lower,
    "substring": substring,
    "pick": lambda text, variants: _choice(text, variants, extract=False),
    "extract_choice": lambda text, variants: _choice(text, variants, extract=True),
}

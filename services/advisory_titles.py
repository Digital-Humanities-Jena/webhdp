"""Lossless plain-text projection of the supported Figshare title markup."""
from html.entities import html5
import re


TAG_START = re.compile(r"<(?:/?[A-Za-z]|[!?])")
TAG = re.compile(r"<(/?)(p|i|b|em|strong|br|sup|sub)\s*(/?)>", re.IGNORECASE | re.ASCII)
ENTITY = re.compile(r"&(#(?:[xX][a-fA-F0-9]+|[0-9]+)|[A-Za-z][A-Za-z0-9]*);")
SCRIPT_CHARS = "0123456789+-=()"
SCRIPTS = {
    "sub": str.maketrans(SCRIPT_CHARS, "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎"),
    "sup": str.maketrans(SCRIPT_CHARS, "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾"),
}


def _character_reference(match):
    name = match[1]
    if name.startswith("#"):
        number = int(name[2:], 16) if name[1:2].lower() == "x" else int(name[1:], 10)
        if not (number in (9, 10, 13) or 32 <= number <= 0xD7FF or 0xE000 <= number <= 0xFFFD or 0x10000 <= number <= 0x10FFFF):
            raise ValueError("Invalid character reference in Figshare title.")
        return chr(number)
    try:
        return html5[name + ";"]
    except KeyError:
        raise ValueError("Unknown character reference in Figshare title.") from None


def figshare_title(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Figshare title is missing.")
    stack = []
    parts = []
    position = 0
    rich = False
    while True:
        opening = TAG_START.search(value, position)
        end = opening.start() if opening else len(value)
        part = ENTITY.sub(_character_reference, value[position:end])
        if stack and stack[-1] in SCRIPTS:
            if not part or any(char not in SCRIPT_CHARS for char in part):
                raise ValueError("The Figshare title contains a script that cannot be represented faithfully.")
            part = part.translate(SCRIPTS[stack[-1]])
        parts.append(part)
        if opening is None:
            break
        token = TAG.match(value, end)
        if not token:
            raise ValueError("The Figshare title contains unsupported markup or attributes.")
        closing, name, empty = token.groups()
        name = name.lower()
        if closing:
            if empty or not stack or stack.pop() != name:
                raise ValueError("Unbalanced markup in Figshare title.")
        elif name != "br":
            if empty or name == "p" and stack or stack and stack[-1] in SCRIPTS:
                raise ValueError("Unsupported tag nesting in Figshare title.")
            stack.append(name)
        elif stack and stack[-1] in SCRIPTS:
            raise ValueError("Unsupported line break in a subscript or superscript.")
        if name in ("p", "br"):
            parts.append(" ")
        position = token.end()
        rich = True
    if stack:
        raise ValueError("Unbalanced markup in Figshare title.")
    result = "".join(parts)
    if rich:
        result = re.sub(r"[ \t\r\n\f]+", " ", result).strip(" ")
    if not result.strip():
        raise ValueError("Figshare title has no plain text.")
    return result

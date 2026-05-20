"""
Sequential shot name resolver (first / second name → full list).
"""
from __future__ import annotations

import re


_NAME_RE = re.compile(r"^(.*?)(\d+)$")


def parse_numbered_name(name: str) -> tuple[str, int, int]:
    """Return (prefix, number, zero_pad_width). Non-numbered names get width 0."""
    text = (name or "").strip()
    match = _NAME_RE.match(text)
    if not match:
        return text, 0, 0
    prefix, digits = match.group(1), match.group(2)
    return prefix, int(digits), len(digits)


def resolve_shot_names(
    first_name: str,
    second_name: str,
    count: int,
    *,
    use_prefix: bool = True,
) -> list[str]:
    """
    Build ``count`` shot names from two examples.

    Example: ``sh0010``, ``sh0020``, count=10 → sh0010 … sh0100 (step 10).
    """
    count = max(1, int(count))
    first = (first_name or "shot_001").strip()
    second = (second_name or first).strip()

    prefix1, num1, pad1 = parse_numbered_name(first)
    prefix2, num2, pad2 = parse_numbered_name(second)
    prefix = prefix1 if use_prefix else ""
    pad = max(pad1, pad2, len(str(num1)), len(str(num2)))

    if count == 1:
        return [first]

    if num1 == 0 and num2 == 0:
        return [f"{prefix}{i + 1:0{max(3, pad)}d}" for i in range(count)]

    step = num2 - num1
    if step == 0:
        step = 1

    names: list[str] = []
    for index in range(count):
        number = num1 + index * step
        if pad > 0:
            names.append(f"{prefix}{number:0{pad}d}")
        else:
            names.append(f"{prefix}{number}")
    return names


def preview_shot_names(
    first_name: str,
    second_name: str,
    count: int,
    *,
    use_prefix: bool = True,
    max_show: int = 4,
) -> str:
    """Human-readable preview for the batch dialog."""
    names = resolve_shot_names(first_name, second_name, count, use_prefix=use_prefix)
    if len(names) <= max_show:
        return ", ".join(names)
    head = ", ".join(names[:max_show])
    return f"{head} … {names[-1]}"

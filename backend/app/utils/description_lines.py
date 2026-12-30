# SPDX-License-Identifier: MPL-2.0
"""Preserve multiple notes in a single language of a submodel element description."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from basyx.aas import model


class PreservedDescriptionNotice(str):
    """The reader preserved every note. A plain string never grants this status."""


@dataclass
class Review:
    extra: int = 0
    affected: int = 0
    blocked: int = 0

    def notices(self) -> Iterator[str]:
        if self.extra:
            yield PreservedDescriptionNotice(
                f"Kept {self.extra} additional note(s) in {self.affected} description(s). "
                "Repeated entries for one language appear on separate lines in source order."
            )
        if self.blocked:
            yield (
                f"Cannot preserve {self.blocked} description(s) with repeated language tags. "
                "Use one entry per language with at most 1,023 characters before export."
            )


_current: ContextVar[Review | None] = ContextVar("description_lines", default=None)


@contextmanager
def collect() -> Iterator[Review]:
    review = Review()
    token = _current.set(review)
    try:
        yield review
    finally:
        _current.reset(token)


def _keep(obj: model.SubmodelElement, rows: list[tuple[Any, Any]]) -> None:
    # The SDK normally builds a dictionary and retains only the last item.
    # A description is free text. Never apply this to product values or names.
    review = _current.get()
    if review is None:
        return
    groups: dict[str, list[str]] = {}
    for language, text in rows:
        if not isinstance(language, str) or not isinstance(text, str):
            review.blocked += 1
            return
        groups.setdefault(language, []).append(text)
    # A case change might conflate two labels. Do not silently rewrite the tag.
    if len({lang.casefold() for lang in groups}) != len(groups):
        review.blocked += 1
        return
    if len(groups) == len(rows):
        return
    for lines in groups.values():
        # IDTA-01001 3.1.2 MultiLanguageTextType includes line breaks in the limit.
        if not all(lines) or sum(map(len, lines)) + len(lines) - 1 > 1023:
            review.blocked += 1
            return
    try:
        obj.description = model.MultiLanguageTextType({
            language: "\n".join(lines) for language, lines in groups.items()
        })
    except (ValueError, TypeError):
        review.blocked += 1
        return
    review.affected += 1
    review.extra += len(rows) - len(groups)


def from_json(obj: object, items: Any) -> None:
    if isinstance(obj, model.SubmodelElement) and isinstance(items, list) and len(items) > 1:
        if all(isinstance(item, dict) for item in items):
            _keep(obj, [(item.get("language"), item.get("text")) for item in items])


def from_xml(obj: object, items: Any, namespace: str) -> None:
    if isinstance(obj, model.SubmodelElement) and items is not None and len(items) > 1:
        _keep(obj, [
            (item.findtext(namespace + "language"), item.findtext(namespace + "text"))
            for item in items
        ])

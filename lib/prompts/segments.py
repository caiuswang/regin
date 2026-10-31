"""Which surface and which ``{{variable}}`` produced each stretch of a prompt.

Off by default. Inside ``tracing_segments()``, ``render_surface`` returns a
``Traced`` — a ``str`` whose ``segments`` say where every character came from —
and the engine splices a ``Traced`` context value into the enclosing render
instead of flattening it, so a nested block's text keeps the innermost
surface's attribution. Outside tracing nothing here runs, which is how the
launch prompt stays byte-identical.

Text a call site glues on in Python (``"\\n\\n" + block``) has no surface yet;
it is left unattributed until the enclosing render substitutes it, which then
owns it as that variable's expansion.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterable, Iterator, Optional


@dataclass(frozen=True)
class Segment:
    text: str
    surface: Optional[str]
    variable: Optional[str]

    def as_dict(self) -> dict:
        return {"text": self.text, "surface": self.surface,
                "variable": self.variable}


def _merged(parts: Iterable[Segment]) -> tuple[Segment, ...]:
    out: list[Segment] = []
    for seg in parts:
        if not seg.text:
            continue
        if out and (out[-1].surface, out[-1].variable) == (seg.surface,
                                                            seg.variable):
            out[-1] = Segment(out[-1].text + seg.text, seg.surface,
                              seg.variable)
        else:
            out.append(seg)
    return tuple(out)


class Traced(str):
    """A rendered string that remembers its segments across ``+``."""

    segments: tuple[Segment, ...]

    def __new__(cls, segments: Iterable[Segment]) -> "Traced":
        segs = _merged(segments)
        obj = super().__new__(cls, "".join(s.text for s in segs))
        obj.segments = segs
        return obj

    def __reduce__(self):
        return (Traced, (self.segments,))

    def __add__(self, other):
        if not isinstance(other, str):
            return NotImplemented
        return Traced(self.segments + segments_of(other))

    def __radd__(self, other):
        if not isinstance(other, str):
            return NotImplemented
        return Traced(segments_of(other) + self.segments)


def segments_of(value: str, surface: Optional[str] = None,
                variable: Optional[str] = None) -> tuple[Segment, ...]:
    """``value``'s segments; plain text is attributed to ``surface``/
    ``variable``, and so is a ``Traced``'s still-unattributed text."""
    if isinstance(value, Traced):
        return tuple(seg if seg.surface is not None
                     else Segment(seg.text, surface, variable)
                     for seg in value.segments)
    return (Segment(value, surface, variable),) if value else ()


_TRACING: ContextVar[bool] = ContextVar("prompt_segment_tracing",
                                        default=False)


def tracing() -> bool:
    return _TRACING.get()


@contextmanager
def tracing_segments() -> Iterator[None]:
    token = _TRACING.set(True)
    try:
        yield
    finally:
        _TRACING.reset(token)


__all__ = ["Segment", "Traced", "segments_of", "tracing", "tracing_segments"]

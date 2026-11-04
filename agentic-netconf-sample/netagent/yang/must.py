"""Registry of implementations for YANG ``must`` expressions.

The prototype deliberately does not ship an XPath 1.0 engine. Instead, every
``must`` expression that appears in the model must have a hand-written,
reviewed implementation registered here, keyed by its (whitespace-normalised)
expression text. Loading a model whose ``must`` has no implementation fails,
so the code and the model cannot drift apart silently.

Each check receives the data of the context node (a ``dict`` mapping child
names to values) and returns True if the constraint holds.
"""

from __future__ import annotations

from typing import Callable, Dict



def _normalise(expr: str) -> str:
    return " ".join(expr.split())


_REGISTRY: Dict[str, Callable[[dict], bool]] = {
    # /interfaces/interface/ipv4 in sample-net.yang
    _normalise("(address and prefix-length) or (not(address) and not(prefix-length))"):
        lambda node: ("address" in node) == ("prefix-length" in node),
}


def lookup_must(expression: str) -> Callable[[dict], bool]:
    key = _normalise(expression)
    try:
        return _REGISTRY[key]
    except KeyError:
        # Imported lazily to avoid a circular import at module load time.
        from .schema import UnsupportedYangError
        raise UnsupportedYangError(
            f"no implementation registered for must expression: {key!r}") from None

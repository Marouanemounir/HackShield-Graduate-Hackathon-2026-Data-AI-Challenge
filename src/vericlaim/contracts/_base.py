"""Base class shared by every VeriClaim contract.

Contracts are immutable in depth: ``frozen=True`` forbids attribute reassignment and every
nested ``list``/``dict`` is replaced, after validation, by a read-only subclass. Mutating a
nested collection raises ``TypeError``, so a validated EvidenceStore can never be altered
behind the validators' back (SPEC-00 REQ-9, G2 review codex r1).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, NoReturn, Self

from pydantic import BaseModel, ConfigDict, model_validator


def _blocked(name: str) -> Callable[..., NoReturn]:
    def method(self: object, *args: object, **kwargs: object) -> NoReturn:
        raise TypeError(f"{type(self).__name__} is immutable: {name}() is not allowed")

    method.__name__ = name
    return method


class FrozenList(list[Any]):
    """A ``list`` that refuses every in-place mutation; equal to a plain list with same items."""

    __slots__ = ()

    def __reduce__(self) -> tuple[type[FrozenList], tuple[list[Any]]]:
        return (FrozenList, (list(self),))

    def __hash__(self) -> int:  # type: ignore[override]
        return hash(tuple(self))


class FrozenDict(dict[str, Any]):
    """A ``dict`` that refuses every in-place mutation; equal to a plain dict with same items."""

    __slots__ = ()

    def __reduce__(self) -> tuple[type[FrozenDict], tuple[dict[str, Any]]]:
        return (FrozenDict, (dict(self),))

    def __hash__(self) -> int:  # type: ignore[override]
        return hash(tuple(sorted(self.items(), key=lambda kv: kv[0])))


for _name in (
    "append",
    "extend",
    "insert",
    "pop",
    "remove",
    "clear",
    "sort",
    "reverse",
    "__setitem__",
    "__delitem__",
    "__iadd__",
    "__imul__",
):
    setattr(FrozenList, _name, _blocked(_name))

for _name in (
    "pop",
    "popitem",
    "clear",
    "update",
    "setdefault",
    "__setitem__",
    "__delitem__",
    "__ior__",
):
    setattr(FrozenDict, _name, _blocked(_name))


def freeze(value: Any) -> Any:
    """Recursively convert lists and dicts into their read-only counterparts."""
    if isinstance(value, FrozenList | FrozenDict):
        return value
    if isinstance(value, list):
        return FrozenList(freeze(v) for v in value)
    if isinstance(value, dict):
        return FrozenDict({k: freeze(v) for k, v in value.items()})
    return value


class ContractModel(BaseModel):
    """Immutable, strict-shape model: unknown fields are rejected, instances are frozen in depth."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="after")
    def _freeze_nested_collections(self) -> Self:
        for name, value in self.__dict__.items():
            frozen = freeze(value)
            if frozen is not value:
                # Bypass frozen __setattr__: this runs once, inside validation.
                object.__setattr__(self, name, frozen)
        return self

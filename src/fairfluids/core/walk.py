"""Walk a serialized document by the generated model's own shape.

Every consumer of the document used to spell out where things live — "a
Condition is under ``dataset/*/series/*/condition``" — in its own loop. Those
loops were right when written and then missed what the schema grew: a
Condition under ``FittedModel.appliesTo`` was never checked by any validator
rule, and the export dropped the v3.3 top-level ``derivation``.

:func:`walk` reads the containment from ``core.lib`` instead: for every class,
which fields hold another schema class, singly or as a list. A field the
schema adds is walked the moment ``lib.py`` is regenerated.

The walk is over the *serialized dict* (what the validator and the exporters
see), and it is forgiving: a value of the wrong shape (a dict where a list
belongs) is not descended into, and nothing raises. Telling the user about
the shape is the L0 structure rule's job, not the walker's.
"""

from __future__ import annotations

import inspect
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Iterator, Optional

__all__ = ["Node", "children_of", "json_pointer", "walk"]

ROOT = "FAIRFluidsDocument"


def json_pointer(*parts: Any) -> str:
    """RFC 6901 pointer from path segments (``~`` and ``/`` escaped)."""
    return "".join(
        "/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts
    )


@dataclass(frozen=True)
class Node:
    """One schema object found in a document.

    ``ancestors`` runs from the document root down to the parent, so a rule can
    ask what contains the node — the Series or the FittedModel of a Condition.
    """

    cls: str
    pointer: str
    value: dict
    ancestors: tuple["Node", ...] = ()

    def nearest(self, cls: str) -> Optional["Node"]:
        """The closest ancestor of class *cls*, or ``None``."""
        for node in reversed(self.ancestors):
            if node.cls == cls:
                return node
        return None

    @property
    def parent(self) -> Optional["Node"]:
        return self.ancestors[-1] if self.ancestors else None


_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@lru_cache(maxsize=1)
def _schema_classes() -> dict[str, type]:
    from pydantic import BaseModel

    from fairfluids.core import lib

    return {
        name: cls
        for name, cls in vars(lib).items()
        if inspect.isclass(cls) and issubclass(cls, BaseModel) and cls is not BaseModel
        and cls.__module__ == lib.__name__
    }


@lru_cache(maxsize=None)
def children_of(cls_name: str) -> tuple[tuple[str, str, bool], ...]:
    """``(field, child class, is_list)`` for every field of *cls_name* that holds
    another schema class, read from the generated model's annotations."""
    classes = _schema_classes()
    cls = classes.get(cls_name)
    if cls is None:
        return ()
    out: list[tuple[str, str, bool]] = []
    for field_name, info in cls.model_fields.items():
        if field_name.startswith("ld_"):
            continue
        annotation = info.annotation
        text = getattr(annotation, "__forward_arg__", None) or repr(annotation)
        names = [n for n in _NAME.findall(text) if n in classes]
        if not names:
            continue
        is_list = bool(re.search(r"\b[Ll]ist\[", text))
        out.append((field_name, names[0], is_list))
    return tuple(out)


def walk(doc: Any, root: str = ROOT) -> Iterator[Node]:
    """Yield every schema object in *doc*, depth-first, the root included."""
    if not isinstance(doc, dict):
        return
    yield from _walk(root, "", doc, ())


def _walk(cls: str, pointer: str, value: dict, ancestors: tuple[Node, ...]) -> Iterator[Node]:
    node = Node(cls=cls, pointer=pointer, value=value, ancestors=ancestors)
    yield node
    below = (*ancestors, node)
    for field_name, child_cls, is_list in children_of(cls):
        child = value.get(field_name)
        if child is None:
            continue
        if is_list:
            if not isinstance(child, list):
                continue
            for i, item in enumerate(child):
                if isinstance(item, dict):
                    yield from _walk(child_cls, pointer + json_pointer(field_name, i), item, below)
        elif isinstance(child, dict):
            yield from _walk(child_cls, pointer + json_pointer(field_name), child, below)

"""Flexible group-selector resolution, shared by inference and (later) plots.

Extracted from the plotting layer so the inference core does not depend on it
(the full plotting layer is phase 3, pending a viz-helper port).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .data import BayesianGroup

if TYPE_CHECKING:
    from .inference import BayesianFit


def _resolve_group_id(
    fit: "BayesianFit",
    model_name: str,
    selector: Any,
) -> tuple[Any, ...]:
    """Map a flexible group selector to the canonical ``group_id`` tuple.

    Supported selector types:
        * ``None`` — first available group (default).
        * ``int`` — index into the available groups (negative allowed).
        * ``str`` — exact match on ``group_label``; else a unique substring match.
        * ``dict`` — matched against ``metadata["group_by"]`` (or top-level
          ``metadata``); must match exactly one group.
        * ``tuple`` — exact ``group_id`` tuple.
        * :class:`BayesianGroup` — direct group object.
    """
    available = fit.list_groups(model_name)
    if not available:
        raise KeyError(f"No fits available for model {model_name!r}.")

    if selector is None:
        return available[0]

    if isinstance(selector, BayesianGroup):
        if selector.group_id in available:
            return selector.group_id
        raise KeyError(
            f"BayesianGroup {selector.group_label!r} has no fit for model {model_name!r}."
        )

    if isinstance(selector, tuple):
        if selector in available:
            return selector
        raise KeyError(
            f"group_id {selector!r} not found for model {model_name!r}. "
            f"Available group_ids (first 5): {available[:5]}"
        )

    if isinstance(selector, bool):
        raise TypeError(
            "Boolean is not a valid group selector. Pass an int index, label or dict instead."
        )

    if isinstance(selector, int):
        if not (-len(available) <= selector < len(available)):
            raise IndexError(
                f"group index {selector} out of range for {len(available)} fitted groups."
            )
        return available[selector]

    if isinstance(selector, str):
        labels = [fit.get(model_name, gid).group.group_label for gid in available]
        exact = [gid for gid, lbl in zip(available, labels, strict=True) if lbl == selector]
        if exact:
            return exact[0]
        partial = [gid for gid, lbl in zip(available, labels, strict=True) if selector in lbl]
        if len(partial) == 1:
            return partial[0]
        if len(partial) > 1:
            match_labels = [fit.get(model_name, gid).group.group_label for gid in partial]
            raise KeyError(
                f"group label {selector!r} matches multiple groups: {match_labels}. "
                "Be more specific."
            )
        raise KeyError(
            f"No group label matches {selector!r} for model {model_name!r}. "
            f"Available labels: {labels}"
        )

    if isinstance(selector, dict):
        matches: list[tuple[Any, ...]] = []
        for gid in available:
            grp = fit.get(model_name, gid).group
            group_by = grp.metadata.get("group_by", {}) or {}
            meta = grp.metadata
            if all((group_by.get(k) == v) or (meta.get(k) == v) for k, v in selector.items()):
                matches.append(gid)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            match_labels = [fit.get(model_name, gid).group.group_label for gid in matches]
            raise KeyError(
                f"selector {selector!r} matches {len(matches)} groups: {match_labels}. "
                "Be more specific."
            )
        raise KeyError(f"No group matches selector {selector!r} for model {model_name!r}.")

    raise TypeError(
        f"Cannot resolve group selector of type {type(selector).__name__}: {selector!r}. "
        "Pass None, an int index, a label substring, a dict of group_by values, "
        "a group_id tuple, or a BayesianGroup."
    )


__all__ = ["_resolve_group_id"]

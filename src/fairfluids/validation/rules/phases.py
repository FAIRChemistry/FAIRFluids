"""L5 — phase coupling (PHS00x).

Coexisting phases of one equilibrium (VLE/LLE/SLE) are coupled by
``DataPoint.phaseGroup``: the points of a group share one state and differ only
in phase (R4.3). Phase-of references are conditional on the phase itself (R4.4).
"""

from __future__ import annotations

from collections import defaultdict

from fairfluids.validation.index import Indexes
from fairfluids.validation.model import Config, Issue, Severity, json_pointer
from fairfluids.validation.registry import rule


def _input_coords(dp: dict) -> dict:
    """Map ``dimensionID -> value`` for a datapoint's varying inputs."""
    return {
        dv.get("dimensionID"): dv.get("value")
        for dv in (dp.get("inputValue", []) or [])
    }


@rule("PHS001", level=5, severity=Severity.ERROR)
def phs001_phasegroup_coords(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """All DataPoints of a ``phaseGroup`` share identical input coordinates (R4.3)."""
    sev = cfg.severity_for("PHS001", Severity.ERROR)
    issues: list[Issue] = []
    for di, ds in enumerate(doc.get("dataset", []) or []):
        for si, series in enumerate(ds.get("series", []) or []):
            groups: dict[object, list[tuple[int, dict]]] = defaultdict(list)
            for pi, dp in enumerate(series.get("datapoint", []) or []):
                grp = dp.get("phaseGroup")
                if grp is not None:
                    groups[grp].append((pi, dp))

            for grp, members in groups.items():
                if len(members) < 2:
                    continue
                ref_pi, ref_dp = members[0]
                ref_coords = _input_coords(ref_dp)
                for pi, dp in members[1:]:
                    coords = _input_coords(dp)
                    if coords != ref_coords:
                        issues.append(
                            Issue(
                                "PHS001",
                                sev,
                                json_pointer("dataset", di, "series", si, "datapoint", pi),
                                f"phaseGroup {grp!r} member has input coordinates "
                                f"differing from the group",
                                {
                                    "phaseGroup": grp,
                                    "coords": coords,
                                    "expected": ref_coords,
                                },
                            )
                        )
    return issues


@rule("PHS002", level=5, severity=Severity.ERROR)
def phs002_phase_of_requires_phase(doc: dict, idx: Indexes, cfg: Config) -> list[Issue]:
    """``observedPhaseOf`` needs ``observedPhase``; ``Dimension.phaseOf`` needs
    ``Dimension.phase`` (R4.4)."""
    sev = cfg.severity_for("PHS002", Severity.ERROR)
    issues: list[Issue] = []

    for ssi, ss in enumerate(doc.get("stateSpace", []) or []):
        for key in ("inputDimension", "outputDimension"):
            for dmi, dim in enumerate(ss.get(key, []) or []):
                if dim.get("phaseOf") is not None and dim.get("phase") is None:
                    issues.append(
                        Issue(
                            "PHS002",
                            sev,
                            json_pointer("stateSpace", ssi, key, dmi, "phaseOf"),
                            "Dimension.phaseOf set without Dimension.phase",
                            {"phaseOf": dim.get("phaseOf")},
                        )
                    )

    for di, ds in enumerate(doc.get("dataset", []) or []):
        for si, series in enumerate(ds.get("series", []) or []):
            for pi, dp in enumerate(series.get("datapoint", []) or []):
                if dp.get("observedPhaseOf") is not None and dp.get("observedPhase") is None:
                    issues.append(
                        Issue(
                            "PHS002",
                            sev,
                            json_pointer(
                                "dataset", di, "series", si, "datapoint", pi, "observedPhaseOf"
                            ),
                            "DataPoint.observedPhaseOf set without observedPhase",
                            {"observedPhaseOf": dp.get("observedPhaseOf")},
                        )
                    )
    return issues

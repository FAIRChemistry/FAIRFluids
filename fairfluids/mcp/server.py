"""FAIRFluids ThermoML MCP server.

Exposes the ThermoML search -> download -> FAIRFluids conversion -> filter ->
visualization pipeline as MCP tools, so a non-programmer can drive the whole
workflow from natural language in an MCP client (e.g. Claude Desktop).

The tools share state through an on-disk workspace (see :mod:`workspace`): a
search caches its hits, a download writes XML, a conversion writes FAIRFluids
JSON, and filtering/plotting read those converted documents back. Every tool
therefore refers to datasets by their ThermoML DOI, or the shorthand ``"all"``.
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")  # headless: render figures to files, never open a window

import json
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from fairfluids.io.thermoml_api import (
    FilterConfig,
    MixtureMode,
    MixtureType,
    apply_filters,
    build_lucene_query,
    compounds_of,
    doi_of,
    download_xmls,
    poms_of,
    resolve_components,
    search_all,
)
from fairfluids.io.thermoml_to_fairfluids import convert

from . import workspace as ws
from .extract import available_columns, extract_records

mcp = FastMCP("fairfluids-thermoml")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def _property_names(pom: dict[str, Any]) -> list[str]:
    """Property names measured in a PureOrMixtureData block."""
    names: list[str] = []
    for prop in pom.get("Property", []):
        groups = prop.get("Property-MethodID", {}).get("PropertyGroup", {}) or {}
        for body in groups.values():
            if isinstance(body, dict) and body.get("ePropName"):
                names.append(str(body["ePropName"]))
    return names


def _primary_name(compound: dict[str, Any]) -> str:
    """Primary common name of a compound (``sCommonName`` may be a synonym list)."""
    name = compound.get("sCommonName")
    if isinstance(name, list):
        return str(name[0]) if name else ""
    return str(name) if name else ""


def _summarize_hit(hit: dict[str, Any]) -> dict[str, Any]:
    poms = poms_of(hit)
    properties: set[str] = set()
    for pom in poms:
        properties.update(_property_names(pom))
    return {
        "doi": doi_of(hit),
        "compounds": [
            name for c in compounds_of(hit) if (name := _primary_name(c))
        ],
        "n_datasets": len(poms),
        "properties": sorted(properties),
    }


def _mixture_type(value: str) -> MixtureType:
    try:
        return MixtureType(value.lower())
    except ValueError as exc:
        valid = ", ".join(m.value for m in MixtureType)
        raise ValueError(f"mixture_type must be one of: {valid}") from exc


def _selected_records(dois: list[str] | str | None) -> list[dict[str, Any]]:
    """Flatten every converted FAIRFluids document in the DOI selection to rows."""
    want_all = dois in (None, "all", ["all"])
    want_slugs = None if want_all else {ws.doi_slug(d) for d in ws.resolve_doi_selection(dois)}
    records: list[dict[str, Any]] = []
    for path in ws.converted_paths():
        if want_slugs is not None and path.stem not in want_slugs:
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        records.extend(extract_records(doc))
    return records


# --------------------------------------------------------------------------- #
# tools
# --------------------------------------------------------------------------- #

@mcp.tool()
def search_thermoml(
    components: list[str],
    mixture_type: str = "binary",
    custom_component_count: int = 2,
    property_names: list[str] | None = None,
    require_properties: bool = False,
    mode: str = "lenient",
    target_temperature_k: float | None = None,
    temperature_tolerance_k: float = 1.0,
    target_pressure_kpa: float | None = None,
    pressure_tolerance_kpa: float = 2.0,
    resolve_via_pubchem: bool = True,
    max_results: int = 50,
) -> dict[str, Any]:
    """Search the NIST ThermoML archive and filter the hits locally.

    This is the entry point of the pipeline. It builds a Lucene query requiring
    all ``components`` by common name, pages through every hit, then applies the
    same local filters used in the FAIRFluids scripts (mixture size, measured
    properties, temperature/pressure windows). The filtered hits are cached in
    the workspace for :func:`download_thermoml`.

    Args:
        components: Component common names, e.g. ``["choline chloride", "urea"]``.
        mixture_type: ``"pure"``, ``"binary"``, ``"ternary"`` or ``"custom"``.
        custom_component_count: Component count when ``mixture_type="custom"``.
        property_names: Restrict to datasets measuring these properties
            (substring match on the ThermoML property name, e.g. ``["viscosity"]``).
        require_properties: If True, a dataset must actually measure one of
            ``property_names`` to pass the filter.
        mode: ``"lenient"`` (a matching sub-dataset is enough) or ``"strict"``
            (the whole entry must contain only the target components).
        target_temperature_k: Keep only entries with a measurement near this T.
        temperature_tolerance_k: Tolerance around ``target_temperature_k``.
        target_pressure_kpa: Keep only entries with a measurement near this P.
        pressure_tolerance_kpa: Tolerance around ``target_pressure_kpa``.
        resolve_via_pubchem: Resolve component InChIKeys via PubChem for precise
            component matching. Turn off to skip network lookups (looser filter).
        max_results: Cap on the number of summary rows returned (all hits are
            still cached).

    Returns:
        A summary dict with the query, hit counts, any component-resolution
        errors, and a per-dataset list of ``{doi, compounds, n_datasets,
        properties}``.
    """
    names = [c for c in components if c and c.strip()]
    if not names:
        raise ValueError("At least one component common name is required.")

    query = build_lucene_query(names)
    hits = search_all(query)

    if resolve_via_pubchem:
        resolved = resolve_components(names)
    else:
        from fairfluids.io.thermoml_api import ResolvedComponent

        resolved = [ResolvedComponent(common_name=n) for n in names]

    resolution_errors = [
        {"component": r.common_name, "error": r.lookup_error}
        for r in resolved
        if r.lookup_error
    ]

    config = FilterConfig(
        components=resolved,
        mixture_type=_mixture_type(mixture_type),
        custom_component_count=custom_component_count,
        mode=MixtureMode(mode.lower()),
        property_names=property_names or [],
        require_properties=require_properties,
        target_temperature_k=target_temperature_k,
        temperature_tolerance_k=temperature_tolerance_k,
        target_pressure_kpa=target_pressure_kpa,
        pressure_tolerance_kpa=pressure_tolerance_kpa,
    )
    filtered = apply_filters(hits, config)

    meta = {
        "query": query,
        "components": names,
        "mixture_type": mixture_type,
        "property_names": property_names or [],
        "total_hits": len(hits),
        "filtered_hits": len(filtered),
    }
    ws.save_hits(filtered, meta)

    summaries = [_summarize_hit(h) for h in filtered]
    return {
        **meta,
        "resolution_errors": resolution_errors,
        "results": summaries[:max_results],
        "results_truncated": len(summaries) > max_results,
        "workspace": str(ws.workspace_root()),
    }


@mcp.tool()
def list_results() -> dict[str, Any]:
    """Return the summaries of the datasets from the most recent search."""
    hits = ws.load_hits()
    return {
        **ws.load_search_meta(),
        "results": [_summarize_hit(h) for h in hits],
    }


@mcp.tool()
def download_thermoml(dois: list[str] | str = "all") -> dict[str, Any]:
    """Download ThermoML XML files for datasets from the last search.

    Args:
        dois: ``"all"`` for every cached hit, or a list of specific DOIs
            (as returned by :func:`search_thermoml`).

    Returns:
        Counts of saved/skipped/missing/failed files and the download log.
    """
    by_doi = ws.hits_by_doi()
    selection = ws.resolve_doi_selection(dois)
    selected = [by_doi[d] for d in selection if d in by_doi]
    unknown = [d for d in selection if d not in by_doi]
    if not selected:
        return {
            "error": "No matching cached hits. Run search_thermoml first.",
            "unknown_dois": unknown,
        }

    result = download_xmls(selected, ws.xml_dir())
    return {
        "saved": result.saved,
        "skipped": result.skipped,
        "missing": result.miss,
        "errors": result.errors,
        "unknown_dois": unknown,
        "files": [str(p) for p in result.files],
        "log": result.messages,
        "xml_dir": str(ws.xml_dir()),
    }


@mcp.tool()
def convert_to_fairfluids(
    dois: list[str] | str = "all",
    fetch_from_pubchem: bool = True,
) -> dict[str, Any]:
    """Convert downloaded ThermoML XML files into FAIRFluids JSON documents.

    Args:
        dois: ``"all"`` or a list of DOIs to convert. Their XML must already be
            downloaded via :func:`download_thermoml`.
        fetch_from_pubchem: Enrich compounds with PubChem metadata (network).

    Returns:
        Per-dataset conversion outcomes with the output JSON path and a short
        composition summary, plus counts of successes and failures.
    """
    selection = ws.resolve_doi_selection(dois)
    xml_dir = ws.xml_dir()
    out_dir = ws.fairfluids_dir()

    converted: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for doi in selection:
        slug = ws.doi_slug(doi)
        xml_path = xml_dir / f"{slug}.xml"
        if not xml_path.exists():
            failures.append({"doi": doi, "error": "XML not downloaded"})
            continue
        try:
            doc_dict = convert(xml_path, fetch_from_pubchem=fetch_from_pubchem)
            out_path = out_dir / f"{slug}.json"
            out_path.write_text(
                json.dumps(doc_dict, indent=2, default=str), encoding="utf-8"
            )
            cols = available_columns(extract_records(doc_dict))
            converted.append(
                {
                    "doi": doi,
                    "path": str(out_path),
                    "n_fluids": len(doc_dict.get("fluid", [])),
                    "n_measurements": cols["n_records"],
                    "property_types": cols["properties"],
                }
            )
        except Exception as exc:  # noqa: BLE001 - report per-file conversion errors
            failures.append({"doi": doi, "error": str(exc)})

    return {
        "converted": converted,
        "failures": failures,
        "n_converted": len(converted),
        "n_failed": len(failures),
        "fairfluids_dir": str(out_dir),
    }


@mcp.tool()
def filter_measurements(
    fluid_compounds: list[str] | None = None,
    property_type: str | None = None,
    required_compounds: list[str] | None = None,
    dois: list[str] | str = "all",
    limit: int = 500,
) -> dict[str, Any]:
    """Extract measurement rows from converted FAIRFluids documents.

    Mirrors the script-style filtering: pick fluids by composition and a
    property, and get back flat records with temperature, pressure, value,
    uncertainty and per-component mole fractions.

    Args:
        fluid_compounds: Keep only fluids whose compound set exactly matches
            these names (case-insensitive). ``None`` keeps all.
        property_type: Property to extract, e.g. ``"viscosity"`` or
            ``"density"`` (substring match, case-insensitive). ``None`` keeps all.
        required_compounds: Alias for ``fluid_compounds`` — fluids must contain
            exactly these compounds (composition-based selection).
        dois: ``"all"`` or a list of DOIs to read from.
        limit: Cap on the number of returned rows.

    Returns:
        The measurement records and the total number found before the cap.
    """
    records = _selected_records(dois)
    if not records:
        return {"error": "No converted documents. Run convert_to_fairfluids first."}

    want_set = fluid_compounds or required_compounds
    if want_set:
        target = {c.strip().lower() for c in want_set}
        records = [
            r for r in records if {c.lower() for c in r["compounds"]} == target
        ]
    if property_type:
        needle = property_type.strip().lower()
        records = [
            r for r in records if needle in str(r.get("property", "")).lower()
        ]

    return {
        "total": len(records),
        "returned": min(len(records), limit),
        "records": records[:limit],
    }


@mcp.tool()
def discover_plot_options(dois: list[str] | str = "all") -> dict[str, Any]:
    """List the axes, properties and grouping columns available for plotting.

    Call this before :func:`plot_measurements` to see valid ``x_axis`` /
    ``y_axis`` values and which properties and compounds are present.
    """
    records = _selected_records(dois)
    if not records:
        return {"error": "No converted documents. Run convert_to_fairfluids first."}
    return available_columns(records)


@mcp.tool()
def plot_measurements(
    x_axis: str = "temperature",
    y_axis: str = "value",
    property_type: str | None = None,
    fluid_compounds: list[str] | None = None,
    color_by: str = "source_doi",
    plot_type: str = "scatter",
    title: str | None = None,
    dois: list[str] | str = "all",
    filename: str | None = None,
) -> dict[str, Any]:
    """Render a plot from converted FAIRFluids documents and save it as PNG.

    Args:
        x_axis: Numeric column for the x-axis, e.g. ``"temperature"``,
            ``"pressure"`` or a mole-fraction column. See
            :func:`discover_plot_options`.
        y_axis: Numeric column for the y-axis, usually ``"value"``.
        property_type: Restrict to this property, e.g. ``"viscosity"``
            (recommended when a document has several properties).
        fluid_compounds: Restrict to fluids with exactly this compound set.
        color_by: Categorical column that separates series/colours
            (``"source_doi"`` or ``"property"``).
        plot_type: ``"scatter"`` or ``"line"``.
        title: Optional figure title.
        dois: ``"all"`` or a list of DOIs to include.
        filename: Output PNG name (defaults to an auto-generated name).

    Returns:
        The path to the saved PNG figure and the number of points plotted.
    """
    import matplotlib.pyplot as plt

    records = _selected_records(dois)
    if not records:
        return {"error": "No converted documents. Run convert_to_fairfluids first."}

    if fluid_compounds:
        target = {c.strip().lower() for c in fluid_compounds}
        records = [r for r in records if {c.lower() for c in r["compounds"]} == target]
    if property_type:
        needle = property_type.strip().lower()
        records = [r for r in records if needle in str(r.get("property", "")).lower()]

    def _xy(rec: dict[str, Any]) -> tuple[Any, Any]:
        return rec.get(x_axis), rec.get(y_axis)

    series: dict[Any, list[tuple[float, float]]] = {}
    for rec in records:
        x, y = _xy(rec)
        if x is None or y is None:
            continue
        series.setdefault(rec.get(color_by), []).append((x, y))

    if not series:
        return {
            "error": (
                f"No data for x_axis='{x_axis}', y_axis='{y_axis}'. "
                "Call discover_plot_options to see valid columns."
            )
        }

    name = filename or f"{y_axis}_vs_{x_axis}.png"
    if not name.endswith(".png"):
        name += ".png"
    save_path = ws.plots_dir() / name

    fig, ax = plt.subplots(figsize=(10, 6))
    n_points = 0
    for label, points in sorted(series.items(), key=lambda kv: str(kv[0])):
        points.sort(key=lambda p: p[0])
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        n_points += len(points)
        if plot_type == "line":
            ax.plot(xs, ys, marker="o", markersize=3, label=str(label))
        else:
            ax.scatter(xs, ys, s=18, alpha=0.75, label=str(label))

    ax.set_xlabel(x_axis)
    ax.set_ylabel(f"{property_type or y_axis}")
    ax.set_title(title or f"{y_axis} vs {x_axis}")
    if len(series) > 1:
        ax.legend(fontsize="small")
    fig.tight_layout()
    fig.savefig(save_path, dpi=130)
    plt.close(fig)

    return {"plot_path": str(save_path), "n_points": n_points, "n_series": len(series)}


@mcp.tool()
def workspace_status() -> dict[str, Any]:
    """Report what is currently in the workspace: search, XML, docs, plots."""
    root = ws.workspace_root()
    return {
        "workspace": str(root),
        "last_search": ws.load_search_meta(),
        "cached_hits": len(ws.load_hits()),
        "downloaded_xml": len(list(ws.xml_dir().glob("*.xml"))),
        "converted_documents": [p.name for p in ws.converted_paths()],
        "plots": [p.name for p in ws.plots_dir().glob("*.png")],
    }


def main() -> None:
    """Run the MCP server over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()

"""Flatten a converted FAIRFluids document into tabular measurement records.

Works directly on the JSON dict emitted by
:func:`fairfluids.io.thermoml_to_fairfluids.convert`, matching the current
schema where data points live at ``fluid.sample.measurement[]`` with
``parameterValue[]`` (temperature, pressure, mole fractions) and
``propertyValue[]`` (the measured property values).

Each returned record is one property value at one measurement point::

    {
        "source_doi": ...,
        "measurement_id": ...,
        "compounds": ["choline chloride", "1,2-ethanediol", "water"],
        "property": "density",
        "value": 1123.47,
        "uncertainty": 0.16,
        "temperature": 278.15,
        "pressure": 101.0,
        "mole_fractions": {"choline chloride": 0.242, ...},
        "x_choline_chloride": 0.242,   # flattened for plotting convenience
        ...
    }
"""

from __future__ import annotations

from typing import Any


def _slug(name: str) -> str:
    return "x_" + "".join(
        ch.lower() if ch.isalnum() else "_" for ch in str(name)
    ).strip("_")


def _compound_names(doc: dict[str, Any]) -> dict[str, str]:
    return {
        str(c.get("compoundID")): str(c.get("commonName") or c.get("compoundID"))
        for c in doc.get("compound", [])
    }


def extract_records(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten a FAIRFluids document dict into one record per property value."""
    id_to_name = _compound_names(doc)
    records: list[dict[str, Any]] = []

    for fluid in doc.get("fluid", []):
        fluid_compounds = [
            id_to_name.get(str(cid), str(cid)) for cid in fluid.get("compounds", [])
        ]

        # parameterID -> compound name it refers to (for mole fractions)
        param_compound: dict[str, str] = {}
        for param in fluid.get("parameter", []):
            assoc = param.get("associated_compounds") or []
            if assoc:
                param_compound[str(param.get("parameterID"))] = id_to_name.get(
                    str(assoc[0]), str(assoc[0])
                )

        sample = fluid.get("sample") or {}
        for meas in sample.get("measurement", []):
            temperature = pressure = None
            mole_fractions: dict[str, float] = {}
            for pv in meas.get("parameterValue", []):
                name = str(pv.get("parameters", "")).lower()
                value = pv.get("paramValue")
                if value is None:
                    continue
                if "temperature" in name:
                    temperature = value
                elif "pressure" in name:
                    pressure = value
                elif "mole fraction" in name:
                    compound = param_compound.get(str(pv.get("parameterID")))
                    if compound:
                        mole_fractions[compound] = value

            base = {
                "source_doi": meas.get("source_doi"),
                "measurement_id": meas.get("measurement_id"),
                "compounds": fluid_compounds,
                "temperature": temperature,
                "pressure": pressure,
                "mole_fractions": mole_fractions,
            }
            for compound, frac in mole_fractions.items():
                base[_slug(compound)] = frac

            for prop in meas.get("propertyValue", []):
                records.append(
                    {
                        **base,
                        "property": prop.get("properties"),
                        "value": prop.get("propValue"),
                        "uncertainty": prop.get("uncertainty"),
                    }
                )

    return records


def available_columns(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarise plottable columns and category values across records."""
    numeric = {"temperature", "pressure", "value", "uncertainty"}
    mole_cols: set[str] = set()
    properties: set[str] = set()
    compounds: set[str] = set()
    for rec in records:
        properties.add(rec.get("property"))
        compounds.update(rec.get("compounds", []))
        mole_cols.update(k for k in rec if k.startswith("x_"))
    numeric.update(mole_cols)
    return {
        "numeric_columns": sorted(c for c in numeric if c),
        "mole_fraction_columns": sorted(mole_cols),
        "categorical_columns": ["source_doi", "property"],
        "properties": sorted(p for p in properties if p),
        "compounds": sorted(c for c in compounds if c),
        "n_records": len(records),
    }

"""FAIRFluids hand-authoring notebook.

Run the UI (code hidden) with:

    uv run --extra authoring marimo run notebooks/authoring.py

or edit it with ``marimo edit`` instead of ``marimo run``. All domain logic
lives in ``ingest/manual.py``; this file is wiring only.
"""

import marimo

app = marimo.App(width="medium")


@app.cell
def _():
    import sys
    from pathlib import Path

    # Work from a source checkout without installing: prefer an installed
    # ``fairfluids``, fall back to the sibling src/ tree.
    _src = Path(__file__).resolve().parent.parent / "src"
    if _src.is_dir() and str(_src) not in sys.path:
        sys.path.append(str(_src))

    import io
    import json
    from datetime import date

    import marimo as mo
    import pandas as pd

    from fairfluids.core.lib import CompositionType, MethodType
    from fairfluids.ingest import manual as man

    return CompositionType, MethodType, date, io, json, man, mo, pd


@app.cell
def _(mo):
    mo.md("# Messung erfassen\nSample wählen, Tabelle einwerfen, Lücken schließen — fertig.")
    return


@app.cell
def _(mo):
    get_registry_rev, set_registry_rev = mo.state(0)
    return get_registry_rev, set_registry_rev


@app.cell
def _(get_registry_rev, man):
    get_registry_rev()
    samples = man.load_samples()
    return (samples,)


@app.cell
def _(CompositionType, mo, samples):
    sample_pick = mo.ui.dropdown(
        options={f"{s['sampleID']} — {s.get('name', '')}": s["sampleID"] for s in samples},
        label="Registriertes Sample",
    )
    new_id = mo.ui.text(label="Neue Sample-ID", placeholder="GLY-W-60")
    new_name = mo.ui.text(label="Bezeichnung", placeholder="Glycerin/Wasser 60/40")
    new_type = mo.ui.dropdown(
        options=[t.value for t in CompositionType],
        value="mole_fraction",
        label="Basis der Anteile",
    )
    new_comps = mo.ui.text_area(
        label="Komponenten (Name=Anteil, Summe 1)",
        placeholder="Glycerin=0.6, Wasser=0.4",
        rows=2,
    )
    register_btn = mo.ui.run_button(label="Sample registrieren")
    mo.vstack(
        [
            mo.md("## Schritt 1 · Sample"),
            sample_pick,
            mo.accordion(
                {
                    "Neues Sample registrieren": mo.vstack(
                        [new_id, new_name, new_type, new_comps, register_btn]
                    )
                }
            ),
        ]
    )
    return new_comps, new_id, new_name, new_type, register_btn, sample_pick


@app.cell
def _(man, mo, new_comps, new_id, new_name, new_type, register_btn, set_registry_rev):
    _msg = None
    if register_btn.value:
        try:
            man.save_sample(
                {
                    "sampleID": new_id.value.strip(),
                    "name": new_name.value.strip(),
                    "type": new_type.value,
                    "components": man.parse_components(new_comps.value),
                }
            )
            set_registry_rev(lambda v: v + 1)
            _msg = mo.md(f"Gespeichert: {new_id.value}")
        except (ValueError, KeyError) as e:
            _msg = mo.md(f"**Konnte nicht speichern:** {e}")
    _msg
    return


@app.cell
def _(sample_pick, samples, mo):
    mo.stop(not sample_pick.value, mo.md("*Wähle oder registriere zuerst ein Sample.*"))
    sample = next(s for s in samples if s["sampleID"] == sample_pick.value)
    _parts = " · ".join(
        f"{c['commonName']} {c['fraction']:g}" for c in sample["components"]
    )
    mo.md(f"Aktiv: **{sample['sampleID']}** — {_parts} ({sample['type']})")
    return (sample,)


@app.cell
def _(mo):
    file_up = mo.ui.file(kind="area", filetypes=[".csv", ".xlsx"], label="Messdaten (CSV oder Excel)")
    use_demo = mo.ui.checkbox(label="Beispieldaten verwenden")
    mo.vstack([mo.md("## Schritt 2 · Messdaten"), file_up, use_demo])
    return file_up, use_demo


@app.cell
def _(file_up, io, mo, pd, use_demo):
    if file_up.value:
        _f = file_up.value[0]
        _buf = io.BytesIO(_f.contents)
        _df = pd.read_excel(_buf) if _f.name.endswith(".xlsx") else pd.read_csv(_buf)
    elif use_demo.value:
        _df = pd.DataFrame(
            {
                "Temp": [20, 25, 30, 35, 40, 45, 50],
                "Visk": [10.8, 8.9, 7.4, 6.2, 5.2, 4.4, 3.8],
                "Sample": ["GLY-W-60"] * 7,
            }
        )
    else:
        _df = None
    # Define df only AFTER the stop — assigning it before leaks a None global
    # to descendant cells (marimo does not gate a var defined pre-stop).
    mo.stop(_df is None, mo.md("*Lade eine Datei hoch oder nutze die Beispieldaten.*"))
    df = _df
    df
    return (df,)


@app.cell
def _(df, man, mo):
    _guesses = man.guess_mapping(list(df.columns))
    _special = ["ignorieren", "Sample-Name"]
    _quantities = _special + man.quantity_choices()
    quantity_ui = mo.ui.dictionary(
        {
            g["column"]: mo.ui.dropdown(
                options=_quantities,
                value=(
                    "Sample-Name"
                    if g["role"] == "sample"
                    else g["quantity"] if g["role"] in ("input", "output") else "ignorieren"
                ),
                label=f"Spalte „{g['column']}“",
            )
            for g in _guesses
        }
    )
    unit_ui = mo.ui.dictionary(
        {
            g["column"]: mo.ui.text(value=g["ucum"], label="UCUM-Einheit", placeholder="z. B. Cel")
            for g in _guesses
        }
    )
    mo.vstack(
        [
            mo.md("Zuordnung prüfen — geraten aus den Spaltennamen:"),
            mo.hstack([quantity_ui, unit_ui], justify="start", gap=2),
        ]
    )
    return quantity_ui, unit_ui


@app.cell
def _(man, quantity_ui, unit_ui):
    mapping = []
    for _col, _q in quantity_ui.value.items():
        if _q == "ignorieren":
            mapping.append({"column": _col, "quantity": "", "ucum": "", "role": "ignore"})
        elif _q == "Sample-Name":
            mapping.append({"column": _col, "quantity": "", "ucum": "", "role": "sample"})
        else:
            mapping.append(
                {
                    "column": _col,
                    "quantity": _q,
                    "ucum": unit_ui.value[_col].strip(),
                    "role": "output" if _q in man.OUTPUT_QUANTITIES else "input",
                }
            )
    return (mapping,)


@app.cell
def _(MethodType, mo):
    ambient_p = mo.ui.checkbox(label="Umgebungsdruck (101,325 kPa)", value=True)
    pressure_in = mo.ui.number(label="Druck / kPa", value=101.325)
    method_in = mo.ui.dropdown(
        options=["—"] + [m.value for m in MethodType], value="—", label="Methode"
    )
    device_in = mo.ui.text(label="Gerät (optional)", placeholder="Anton Paar MCR 302")
    unc_in = mo.ui.number(label="Messunsicherheit ± % (0 = keine Angabe)", value=0.0)
    mo.vstack(
        [
            mo.md("## Schritt 3 · Kontext (einmal pro Messreihe)"),
            mo.hstack([ambient_p, pressure_in], justify="start", gap=2),
            mo.hstack([method_in, device_in, unc_in], justify="start", gap=2),
        ]
    )
    return ambient_p, device_in, method_in, pressure_in, unc_in


@app.cell
def _(ambient_p, device_in, df, man, mapping, method_in, mo, pressure_in, sample, unc_in):
    _pressure = 101.325 if ambient_p.value else (pressure_in.value or None)
    try:
        doc = man.build_document(
            sample,
            df.to_dict("records"),
            mapping,
            pressure_kpa=_pressure,
            method_type=None if method_in.value == "—" else method_in.value,
            method_description=device_in.value or None,
            output_rel_uncertainty_pct=unc_in.value or None,
            document_id=f"manual_{sample['sampleID']}",
        )
        build_error = None
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        doc = None
        build_error = str(e)
    mo.stop(doc is None, mo.md(f"**Noch nicht baubar:** {build_error}"))
    report, dump = man.run_validation(doc)
    return doc, dump, report


@app.cell
def _(doc, man, mo, report):
    percent, items = man.checklist(doc, report)
    _colors = {"ok": "#1D9E75", "warning": "#BA7517", "error": "#A32D2D", "info": "#888780"}
    _marks = {"ok": "✓", "warning": "!", "error": "✗", "info": "·"}
    _rows = "".join(
        f'<div style="margin:2px 0"><span style="color:{_colors[i["state"]]};'
        f'font-weight:600">{_marks[i["state"]]}</span> {i["text"]}</div>'
        for i in items
    )
    mo.Html(
        f"""<h2>Vollständigkeit: {percent} %</h2>
        <div style="height:10px;border-radius:5px;background:#eee;max-width:480px">
          <div style="height:10px;border-radius:5px;width:{percent}%;background:#1D9E75"></div>
        </div>
        <div style="margin-top:10px">{_rows}</div>"""
    )
    return


@app.cell
def _(df, mapping, mo):
    _ins = [m for m in mapping if m["role"] == "input"]
    _outs = [m for m in mapping if m["role"] == "output"]
    _chart = None
    if _ins and _outs:
        try:
            import matplotlib.pyplot as plt

            _fig, _ax = plt.subplots(figsize=(5.5, 3))
            _ax.plot(df[_ins[0]["column"]], df[_outs[0]["column"]], "o-", color="#1D9E75")
            _ax.set_xlabel(f"{_ins[0]['quantity']} / {_ins[0]['ucum']}")
            _ax.set_ylabel(f"{_outs[0]['quantity']} / {_outs[0]['ucum']}")
            _fig.tight_layout()
            _chart = _fig
        except ImportError:
            _chart = mo.md("*Für die Plot-Vorschau: `uv sync --extra viz`*")
    _chart
    return


@app.cell
def _(date, dump, json, mo, report, sample):
    _status = "" if report.ok() else " — Export trotzdem möglich, Hinweise bleiben gespeichert"
    mo.vstack(
        [
            mo.md(f"## Export{_status}"),
            mo.download(
                data=json.dumps(dump, indent=2, ensure_ascii=False).encode(),
                filename=f"{sample['sampleID']}_{date.today().isoformat()}.json",
                label="FAIRFluids-JSON herunterladen",
            ),
        ]
    )
    return


if __name__ == "__main__":
    app.run()

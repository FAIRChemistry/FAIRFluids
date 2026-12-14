"""Mixture explorer: a Gaussian process over composition and temperature, from Neo4j.

Pick three compounds and a property. The app pulls every measured point of
that system and its sub-systems (pure components, binaries) from the graph,
fits ``analysis.mixture_gp.MixtureGP`` and shows the surface in two
interactive mixing triangles (plotly), side by side: the median and the
model uncertainty. The part the data do not support is greyed out.

Hover a triangle to read values. Draw a small box (or a lasso) in either one
to pick a composition; the sliders follow, and they can be used instead.

Run the UI (code hidden) with:

    .venv/bin/marimo run notebooks/mixture_gp.py

It reads the corpus instance from ``fairfluids-neo4j/.env``. All logic lives
in ``fairfluids_neo4j.query.GraphQuery.mixture_table``,
``fairfluids.analysis.mixture_gp`` and ``fairfluids.viz.ternary``; this file is
wiring only.
"""

import marimo

__generated_with = "0.23.14"
app = marimo.App(width="full")


@app.cell
def _():
    import logging
    import sys
    from pathlib import Path

    # Work from a source checkout without installing.
    _root = Path(__file__).resolve().parent.parent
    for _src in (_root / "src", _root / "fairfluids-neo4j" / "src"):
        if _src.is_dir() and str(_src) not in sys.path:
            sys.path.append(str(_src))
    # The driver logs a warning for every property key a query names that
    # the graph has never stored (optional fields such as coverageFactor).
    logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)

    import marimo as mo
    import numpy as np
    import pandas as pd

    from fairfluids.analysis.mixture_gp import MixtureGP
    from fairfluids.viz.ternary import composition_from_selection, plotly_mixture_ternary
    from fairfluids_neo4j.driver import Neo4jConfig
    from fairfluids_neo4j.query import GraphQuery

    env_file = _root / "fairfluids-neo4j" / ".env"
    return (
        GraphQuery,
        MixtureGP,
        Neo4jConfig,
        composition_from_selection,
        env_file,
        mo,
        np,
        pd,
        plotly_mixture_ternary,
    )


@app.cell
def _(mo):
    compounds_input = mo.ui.text(
        value="choline chloride, glycerol, water", label="Compounds (3, comma-separated)",
        full_width=True,
    )
    property_input = mo.ui.dropdown(
        ["viscosity", "density", "speed_of_sound", "refractive_index"],
        value="viscosity", label="Property",
    )
    unreviewed = mo.ui.checkbox(
        value=True, label="Include unreviewed documents (all ThermoML imports are)"
    )
    mo.vstack([
        mo.md("# Mixture explorer\nGP surface over composition and temperature, "
              "fitted to every measured point in the graph."),
        compounds_input, mo.hstack([property_input, unreviewed], justify="start"),
    ])
    return compounds_input, property_input, unreviewed


@app.cell
def _(GraphQuery, Neo4jConfig, compounds_input, env_file, mo, property_input, unreviewed):
    names = [c.strip() for c in compounds_input.value.split(",") if c.strip()]
    mo.stop(len(names) != 3, mo.callout(mo.md("Enter exactly three compounds."), kind="warn"))
    try:
        with GraphQuery(Neo4jConfig.from_env(env_file)) as _graph:
            data = _graph.mixture_table(
                property_input.value, names, include_unreviewed=unreviewed.value
            )
    except Exception as _exc:  # shown in the app, not raised
        mo.stop(True, mo.callout(mo.md(f"**Query failed:** {_exc}"), kind="danger"))
    mo.stop(data.empty, mo.callout(mo.md("No measured points for this system."), kind="warn"))
    components = data.attrs["components"]
    prop = data.attrs["property"]
    short = [c[len("mole_fraction("):-1] for c in components]
    # Show Pa.s as mPa·s: viscosities of mixtures read better that way.
    scale, unit = (1000.0, "mPa·s") if prop.endswith("[Pa.s]") else (
        1.0, prop.split("[")[-1].rstrip("]") if "[" in prop else "")
    return components, data, prop, scale, short, unit


@app.cell
def _(data, mo):
    _per_system = (
        data.groupby("system")
        .agg(points=("doi", "size"), sources=("doi", "nunique"),
             T_min=("temperature [K]", "min"), T_max=("temperature [K]", "max"))
        .reset_index()
    )
    _dropped = data.attrs.get("dropped") or {}
    mo.accordion({
        f"Data: {len(data)} points from {data['doi'].nunique()} sources": mo.vstack([
            mo.md(f"Left out: {_dropped}" if _dropped else ""),
            mo.ui.table(_per_system, selection=None),
        ]),
    })
    return


@app.cell
def _(MixtureGP, components, data, mo, prop):
    # Cached on disk (notebooks/__marimo__/cache): the same data come back
    # from the graph → the fitted model is restored instead of refitted, also
    # after a restart. New data or changed code invalidate the cache.
    with mo.status.spinner(title="Fitting the Gaussian process…"):
        with mo.persistent_cache(name="mixture_gp_fit"):
            model = MixtureGP.from_frame(
                data, components, prop, uncertainty_column=f"{prop} ±",
                log=bool((data[prop] > 0).all()),
            )
    return (model,)


@app.cell
def _(mo):
    # The selected composition lives in one place; the sliders and a box
    # selection in the triangle both write to it.
    get_selected, set_selected = mo.state((0.2, 0.4, 0.4), allow_self_loops=True)
    return get_selected, set_selected


@app.cell
def _(data, mo):
    temperature = mo.ui.slider(
        float(data["temperature [K]"].min()), float(data["temperature [K]"].max()),
        step=0.5, value=303.15 if data["temperature [K]"].between(298, 310).any()
        else float(data["temperature [K]"].median()),
        label="T [K]", show_value=True, full_width=True,
    )
    max_sd = mo.ui.slider(0.05, 1.0, step=0.05, value=0.25,
                          label="grey where sd(ln) >", show_value=True)
    max_distance = mo.ui.slider(0.05, 1.0, step=0.05, value=0.2,
                                label="…or distance to data >", show_value=True)
    mo.vstack([temperature, mo.hstack([max_sd, max_distance], justify="start")])
    return max_distance, max_sd, temperature


@app.cell
def _(get_selected, mo, set_selected, short):
    _x = get_selected()

    def _set_first(value):
        _cur = get_selected()
        _second = min(_cur[1], 1.0 - value)
        set_selected((value, _second, round(1.0 - value - _second, 4)))

    def _set_second(value):
        _cur = get_selected()
        _first = min(_cur[0], 1.0 - value)
        set_selected((_first, value, round(1.0 - _first - value, 4)))

    x0 = mo.ui.slider(0.0, 1.0, step=0.01, value=round(_x[0], 2), label=f"x({short[0]})",
                      show_value=True, full_width=True, on_change=_set_first)
    x1 = mo.ui.slider(0.0, 1.0, step=0.01, value=round(_x[1], 2), label=f"x({short[1]})",
                      show_value=True, full_width=True, on_change=_set_second)
    mo.vstack([
        mo.hstack([x0, x1]),
        mo.md(f"x({short[2]}) = {_x[2]:.3f} · or draw a small box in the triangle"),
    ])
    return


@app.cell
def _(model, temperature):
    surface = model.surface(temperature.value, resolution=50)
    return (surface,)


@app.cell
def _(
    components,
    composition_from_selection,
    data,
    get_selected,
    max_distance,
    max_sd,
    mo,
    model,
    plotly_mixture_ternary,
    prop,
    scale,
    set_selected,
    surface,
    unit,
):
    def _triangle(color):
        # Median and uncertainty side by side; a box drawn in either one
        # picks the composition.
        _figure = plotly_mixture_ternary(
            surface, components, color=color, data=data, property_column=prop,
            selected=get_selected(), max_sd=max_sd.value, max_distance=max_distance.value,
            property_label=f"{prop.split(' [')[0]} [{unit}]", scale=scale, log=model.log,
            height=480,
        )
        # No plotly legends: they would shift one triangle against the
        # other; a shared caption sits below instead.
        _figure.update_layout(margin=dict(l=85, r=110, t=60, b=40), showlegend=False)

        def _pick(selection):
            _composition = composition_from_selection(_figure, selection)
            if _composition is not None:
                set_selected(_composition)

        return mo.ui.plotly(_figure, on_change=_pick)

    # marimo syncs a UI element (and calls its on_change) only when it is
    # bound to a global name, so both widgets get one.
    median_triangle = _triangle("median")
    sd_triangle = _triangle("sd")
    mo.vstack([
        mo.hstack([median_triangle, sd_triangle], widths="equal", gap=1),
        mo.md(
            "<small>Squares: model · light grey: not supported by data · "
            "○ measured within ±2.5 K · ★ selected · draw a box in either "
            "triangle to pick a composition</small>"
        ).center(),
    ])
    return median_triangle, sd_triangle


@app.cell
def _(get_selected, max_distance, max_sd, mo, model, prop, scale, short, temperature, unit):
    selected = get_selected()
    point = model.at(selected, temperature.value)
    _comp = ", ".join(f"x({n}) = {v:.3f}" for n, v in zip(short, selected, strict=True))
    _supported = point["sd"] <= max_sd.value and point["distance_to_data"] <= max_distance.value
    _text = mo.md(
        f"### {prop.split(' [')[0]} = {point['median'] * scale:.4g} {unit}\n"
        f"95 % band {point['lo95'] * scale:.4g} – {point['hi95'] * scale:.4g} {unit} · "
        f"sd(ln) {point['sd']:.3f} · distance to nearest measured composition "
        f"{point['distance_to_data']:.3f}\n\n"
        f"at {_comp}, T = {temperature.value:.2f} K ({temperature.value - 273.15:.1f} °C)"
    )
    mo.callout(
        _text if _supported else mo.vstack([
            _text, mo.md("**Extrapolated:** no measurement near this composition; "
                         "the value is the model's guess, not data."),
        ]),
        kind="success" if _supported else "warn",
    )
    return (selected,)


@app.cell
def _(components, data, mo, np, pd, prop, selected, temperature):
    _near = data[(data["temperature [K]"] - temperature.value).abs() <= 2.5].copy()
    _near["distance"] = np.sqrt(((_near[components].to_numpy() - np.asarray(selected)) ** 2).sum(1))
    _cols = [*components, "temperature [K]", prop, f"{prop} ±", "distance", "doi"]
    nearest = _near.sort_values("distance").head(8)[_cols].round(5).reset_index(drop=True)
    mo.vstack([
        mo.md("#### Nearest measured points (±2.5 K)"),
        mo.ui.table(pd.DataFrame(nearest), selection=None),
    ])
    return


@app.cell
def _(mo, model):
    cv = model.cross_validate().round(3)
    mo.accordion({
        "Leave-one-source-out check": mo.vstack([
            mo.md(
                "Each source is held out and predicted from the rest. `rmse` and "
                "`bias` are in ln units (0.1 ≈ 10 %); `coverage95` is the share of "
                "its points inside the 95 % band. A source that sits at a "
                "composition others also measured (`distance_to_rest` ≈ 0) but "
                "misses the band disagrees with them, e.g. through water content."
            ),
            mo.ui.table(cv, selection=None),
        ]),
        "Model": mo.md(
            "ln y = Σ xᵢ (Aᵢ + Bᵢ·1000/T) + GP(x, 1000/T) + noise. The ideal-mixing "
            "coefficients are integrated out under a broad prior; the GP carries the "
            f"excess part. Fitted: `{model.summary()}`"
        ),
    })
    return


if __name__ == "__main__":
    app.run()

"""Ternary (mixing-triangle) plots of a model surface plus the measured points.

Built for :meth:`fairfluids.analysis.mixture_gp.MixtureGP.surface`, but any
frame with three mole-fraction columns and a value column works. Two
renderers:

* ``plot_mixture_gp`` / ``plot_ternary`` — matplotlib, static (papers,
  reports). The part of the triangle the data do not support is hatched.
* ``plotly_mixture_ternary`` — plotly, interactive (the marimo app). Hover
  shows the numbers. A box or lasso selection is turned back into a
  composition by ``composition_from_selection``. Unsupported grid points are
  grey. Needs ``plotly``, which is imported only when this function is called.

Either way an interpolated number is never shown with the authority of a
measured one.

Coordinates: component 0 at the lower left, 1 at the lower right, 2 at the
top.
"""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np
import pandas as pd

_SQRT3_2 = np.sqrt(3.0) / 2.0


def to_cartesian(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Map compositions ``(x0, x1, x2)`` to plane coordinates."""

    x = np.atleast_2d(np.asarray(x, dtype=float))
    total = x.sum(1)
    return (x[:, 1] + 0.5 * x[:, 2]) / total, (_SQRT3_2 * x[:, 2]) / total


def _short(label: str) -> str:
    if label.startswith("mole_fraction(") and label.endswith(")"):
        return label[len("mole_fraction("):-1]
    return label


def _frame_triangle(ax, labels: Sequence[str]) -> None:
    corners = np.array([[0, 0], [1, 0], [0.5, _SQRT3_2], [0, 0]])
    ax.plot(corners[:, 0], corners[:, 1], color="0.2", lw=1.0, zorder=5)
    for frac in (0.2, 0.4, 0.6, 0.8):  # light grid, one family per component
        for i in range(3):
            a = np.zeros((2, 3))
            a[:, i] = frac
            j, k = [n for n in range(3) if n != i]
            a[0, j], a[1, k] = 1 - frac, 1 - frac
            gx, gy = to_cartesian(a)
            ax.plot(gx, gy, color="0.85", lw=0.5, zorder=1)
    offsets = [(-0.04, -0.05, "right"), (1.04, -0.05, "left"), (0.5, _SQRT3_2 + 0.04, "center")]
    for (px, py, ha), label in zip(offsets, labels, strict=True):
        ax.text(px, py, _short(label), ha=ha, va="center", fontsize=10)
    ax.set_xlim(-0.12, 1.12)
    ax.set_ylim(-0.12, _SQRT3_2 + 0.1)
    ax.set_aspect("equal")
    ax.axis("off")


def plot_ternary(
    surface: pd.DataFrame,
    components: Sequence[str],
    value: str = "median",
    *,
    ax=None,
    log: bool = False,
    supported: Optional[np.ndarray] = None,
    data: Optional[pd.DataFrame] = None,
    data_value: Optional[str] = None,
    selected: Optional[Sequence[float]] = None,
    cmap: str = "viridis",
    levels: int = 24,
    label: Optional[str] = None,
    title: Optional[str] = None,
):
    """Filled contours of *value* over the triangle.

    *supported* is a boolean per surface row; triangles touching an
    unsupported row are left hatched. *data* rows (same component columns) are
    drawn as dots, coloured by *data_value* on the same scale when given.
    """

    import matplotlib.pyplot as plt
    from matplotlib import colors, ticker, tri

    if len(components) != 3:
        raise ValueError("a ternary plot needs exactly three components")
    if ax is None:
        _, ax = plt.subplots(figsize=(5.4, 4.8))
    cx, cy = to_cartesian(surface[list(components)].to_numpy())
    z = surface[value].to_numpy(dtype=float)
    triangulation = tri.Triangulation(cx, cy)
    if supported is not None:
        supported = np.asarray(supported, dtype=bool)
        triangulation.set_mask(~supported[triangulation.triangles].all(axis=1))

    finite = z[np.isfinite(z) & (supported if supported is not None else True)]
    if finite.size == 0:
        finite = z[np.isfinite(z)]
    if log:
        norm = colors.LogNorm(vmin=finite.min(), vmax=finite.max())
        boundaries = np.geomspace(finite.min(), finite.max(), levels)
    else:
        norm = colors.Normalize(vmin=finite.min(), vmax=finite.max())
        boundaries = np.linspace(finite.min(), finite.max(), levels)

    # hatched background = no support; the coloured contours cover the rest
    background = plt.Polygon(
        [[0, 0], [1, 0], [0.5, _SQRT3_2]], closed=True, facecolor="0.93",
        edgecolor="none", hatch="///", zorder=0,
    )
    background.set_edgecolor("0.75")
    background.set_linewidth(0)
    ax.add_patch(background)
    filled = ax.tricontourf(triangulation, z, levels=boundaries, norm=norm, cmap=cmap,
                            extend="both", zorder=2)
    _frame_triangle(ax, components)

    if data is not None and len(data):
        dx, dy = to_cartesian(data[list(components)].to_numpy())
        kwargs = dict(s=22, edgecolors="white", linewidths=0.8, zorder=6)
        if data_value is not None and data_value in data:
            ax.scatter(dx, dy, c=data[data_value].to_numpy(dtype=float), norm=norm,
                       cmap=cmap, **kwargs)
        else:
            ax.scatter(dx, dy, color="black", **kwargs)
    if selected is not None:
        sx, sy = to_cartesian(np.asarray(selected, dtype=float)[None, :])
        ax.scatter(sx, sy, marker="*", s=220, color="#e4572e", edgecolors="white",
                   linewidths=1.0, zorder=7)

    bar = ax.figure.colorbar(filled, ax=ax, shrink=0.75, pad=0.1)
    readable = ticker.FuncFormatter(lambda v, _: f"{v:.3g}")
    if log:
        bar.ax.yaxis.set_major_locator(ticker.LogLocator(subs=(1.0, 2.0, 5.0)))
        bar.ax.yaxis.set_minor_formatter(ticker.NullFormatter())
    else:
        bar.ax.yaxis.set_major_locator(ticker.MaxNLocator(6))
    bar.ax.yaxis.set_major_formatter(readable)
    if label:
        bar.set_label(label)
    if title:
        ax.set_title(title, fontsize=11)
    return ax


def plot_mixture_gp(
    surface: pd.DataFrame,
    components: Sequence[str],
    *,
    data: Optional[pd.DataFrame] = None,
    property_column: Optional[str] = None,
    selected: Optional[Sequence[float]] = None,
    max_sd: float = 0.35,
    max_distance: Optional[float] = None,
    property_label: str = "property",
    log: bool = True,
    data_window_k: float = 2.5,
):
    """Two panels: the median property, and the model's own uncertainty.

    A grid point counts as supported when its posterior sd (in the model's
    units, ln units for a log model) is below *max_sd* and, if given, it lies
    within *max_distance* of a measured composition. Of *data*, only points
    within *data_window_k* of the surface's temperature are drawn.
    """

    import matplotlib.pyplot as plt

    temperature = surface["temperature [K]"].iloc[0]
    if data is not None:
        data = data[(data["temperature [K]"] - temperature).abs() <= data_window_k]
    supported = surface["sd"].to_numpy() <= max_sd
    if max_distance is not None:
        supported &= surface["distance_to_data"].to_numpy() <= max_distance
    fig, (left, right) = plt.subplots(1, 2, figsize=(12.5, 5.0))
    plot_ternary(
        surface, components, "median", ax=left, log=log, supported=supported,
        data=data, data_value=property_column, selected=selected,
        label=property_label,
        title=f"Median at {temperature:.2f} K ({temperature - 273.15:.1f} °C)",
    )
    plot_ternary(
        surface, components, "sd", ax=right, log=False, data=data, selected=selected,
        cmap="magma_r",
        label="posterior sd" + (" of ln (≈ relative)" if log else ""),
        title="Model uncertainty",
    )
    if max_distance is None:
        rule = f"sd > {max_sd:g}"
    else:
        rule = f"sd > {max_sd:g} or > {max_distance:g} from a measured composition"
    fig.text(0.01, 0.01, f"Hatched: not supported by data ({rule}). "
             f"Dots: measurements within ±{data_window_k:g} K.", fontsize=8, color="0.35")
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Interactive version (plotly)
# ---------------------------------------------------------------------------


def supported_mask(
    surface: pd.DataFrame, max_sd: float, max_distance: Optional[float] = None
) -> np.ndarray:
    """Grid rows the data support: sd below *max_sd*, close to a measured composition."""

    mask = surface["sd"].to_numpy() <= max_sd
    if max_distance is not None:
        mask &= surface["distance_to_data"].to_numpy() <= max_distance
    return mask


def _nice_log_ticks(lo: float, hi: float) -> list[float]:
    decades = range(int(np.floor(np.log10(lo))), int(np.ceil(np.log10(hi))) + 1)
    ticks = [m * 10.0**d for d in decades for m in (1, 2, 5)]
    return [t for t in ticks if lo <= t <= hi] or [lo, hi]


def plotly_mixture_ternary(
    surface: pd.DataFrame,
    components: Sequence[str],
    *,
    color: str = "median",
    data: Optional[pd.DataFrame] = None,
    property_column: Optional[str] = None,
    selected: Optional[Sequence[float]] = None,
    max_sd: float = 0.25,
    max_distance: Optional[float] = 0.2,
    property_label: str = "property",
    scale: float = 1.0,
    log: bool = True,
    data_window_k: float = 2.5,
    marker_size: Optional[int] = None,
    height: int = 560,
):
    """The model surface as an interactive ternary plot.

    *color* is ``"median"`` (the property, ×*scale*, log colour scale when
    *log*) or ``"sd"`` (posterior sd). In the median map unsupported grid
    points are drawn grey and faint; the sd map colours every point. Hovering any point shows the median, the 95 % band, the sd
    and the distance to data. Measured points within *data_window_k* of the
    surface temperature are drawn with their DOI.

    Every trace carries the composition in ``customdata[:, :3]`` (in the
    order of *components*), so :func:`composition_from_selection` can turn a
    box or lasso selection back into a composition. The figure opens in
    box-select mode.
    """

    import plotly.graph_objects as go

    if len(components) != 3:
        raise ValueError("a ternary plot needs exactly three components")
    names = [_short(c) for c in components]
    temperature = float(surface["temperature [K]"].iloc[0])
    x = surface[list(components)].to_numpy(dtype=float)
    supported = supported_mask(surface, max_sd, max_distance)
    if color == "sd":
        # The uncertainty map is most informative exactly where the data
        # are thin, so nothing is greyed out in it.
        supported = np.ones(len(surface), dtype=bool)
    median = surface["median"].to_numpy(dtype=float) * scale
    lo = surface["lo95"].to_numpy(dtype=float) * scale
    hi = surface["hi95"].to_numpy(dtype=float) * scale
    sd = surface["sd"].to_numpy(dtype=float)
    dist = surface["distance_to_data"].to_numpy(dtype=float)
    custom = np.column_stack([x, median, lo, hi, sd, dist])

    if color == "sd":
        values, colorscale = sd, "Magma_r"
        bar = dict(title=dict(text="sd (ln)"))
    elif color == "median":
        ok = supported if supported.any() else np.ones_like(supported)
        if log:
            values, colorscale = np.log10(median), "Viridis"
            ticks = _nice_log_ticks(median[ok].min(), median[ok].max())
            bar = dict(title=dict(text=property_label), tickvals=np.log10(ticks).tolist(),
                       ticktext=[f"{t:.3g}" for t in ticks])
        else:
            values, colorscale = median, "Viridis"
            bar = dict(title=dict(text=property_label))
        cmin, cmax = values[ok].min(), values[ok].max()
    else:
        raise ValueError("color must be 'median' or 'sd'")
    if color == "sd":
        cmin, cmax = values.min(), values.max()
    # Keep the bar clear of the lower-right corner label.
    bar.update(x=1.08, xpad=10, len=0.8, thickness=16)
    bar["title"]["side"] = "right"

    resolution = int(round(np.sqrt(2 * len(surface)))) - 1
    # About one grid step: the triangle's side is roughly the plot height minus
    # the margins, divided into *resolution* steps.
    size = marker_size or max(3, int(round((height - 130) / max(resolution, 1) * 1.05)))
    hover = (
        f"{names[0]} %{{customdata[0]:.3f}}<br>{names[1]} %{{customdata[1]:.3f}}"
        f"<br>{names[2]} %{{customdata[2]:.3f}}<br>"
        f"<b>{property_label} %{{customdata[3]:.4g}}</b>"
        f"<br>95 %: %{{customdata[4]:.4g}} – %{{customdata[5]:.4g}}"
        "<br>sd(ln) %{customdata[6]:.3f} · distance to data %{customdata[7]:.3f}"
    )

    def ternary(trace_x, **kwargs):
        # plotly: a = top, b = lower left, c = lower right
        return go.Scatterternary(a=trace_x[:, 2], b=trace_x[:, 0], c=trace_x[:, 1],
                                 mode="markers", **kwargs)

    fig = go.Figure()
    fig.add_trace(ternary(
        x[supported], customdata=custom[supported], name="model",
        marker=dict(size=size, symbol="square", color=values[supported],
                    colorscale=colorscale, cmin=cmin, cmax=cmax, colorbar=bar,
                    line=dict(width=0)),
        hovertemplate=hover + "<extra>model</extra>",
    ))
    fig.add_trace(ternary(
        x[~supported], customdata=custom[~supported], name="not supported by data",
        marker=dict(size=size, symbol="square", color="rgba(160,160,160,0.25)",
                    line=dict(width=0)),
        hovertemplate=hover + "<extra>extrapolated</extra>",
    ))

    if data is not None and len(data):
        near = data[(data["temperature [K]"] - temperature).abs() <= data_window_k]
        if len(near):
            dx = near[list(components)].to_numpy(dtype=float)
            measured = (near[property_column].to_numpy(dtype=float) * scale
                        if property_column else np.full(len(near), np.nan))
            dcustom = np.column_stack([dx, measured, near["temperature [K]"].to_numpy()])
            fig.add_trace(ternary(
                dx, customdata=dcustom, text=near.get("doi"), name="measured",
                marker=dict(size=8, color="white", line=dict(width=1.5, color="black")),
                hovertemplate=(
                    f"{names[0]} %{{customdata[0]:.3f}}<br>{names[1]} %{{customdata[1]:.3f}}"
                    f"<br>{names[2]} %{{customdata[2]:.3f}}<br>"
                    f"<b>measured {property_label} %{{customdata[3]:.4g}}</b>"
                    "<br>T %{customdata[4]:.2f} K<br>%{text}<extra>measured</extra>"
                ),
            ))
    if selected is not None:
        sel = np.asarray(selected, dtype=float)[None, :]
        fig.add_trace(ternary(
            sel, customdata=np.column_stack([sel, [[np.nan]]]), name="selected",
            marker=dict(size=18, symbol="star", color="#e4572e",
                        line=dict(width=1.2, color="white")),
            hoverinfo="skip",
        ))

    axis = dict(min=0, linewidth=1.5, ticks="outside", tickformat=".1f")
    fig.update_layout(
        ternary=dict(
            sum=1,
            aaxis=dict(title=names[2], **axis),
            baxis=dict(title=names[0], **axis),
            caxis=dict(title=names[1], **axis),
            bgcolor="rgba(0,0,0,0)",
        ),
        dragmode="select",
        clickmode="event+select",
        showlegend=True,
        legend=dict(orientation="h", y=-0.12, x=0.5, xanchor="center"),
        margin=dict(l=90, r=130, t=70, b=50),
        height=height,
        title=dict(
            text=(f"{'Median' if color == 'median' else 'Model uncertainty'} at "
                  f"{temperature:.2f} K ({temperature - 273.15:.1f} °C)"),
            x=0.5,
        ),
    )
    return fig


def composition_from_selection(figure, selection: Sequence[dict]) -> Optional[tuple]:
    """Mean composition of the points a box/lasso selection caught.

    *selection* is what a plotly selection event reports (marimo's
    ``mo.ui.plotly(...).value``): dicts with ``curveNumber`` and
    ``pointIndex``. Points of any trace built by
    :func:`plotly_mixture_ternary` count; an empty selection gives ``None``.
    """

    rows = []
    for point in selection or []:
        curve = point.get("curveNumber")
        index = point.get("pointIndex", point.get("pointNumber"))
        if curve is None or index is None or curve >= len(figure.data):
            continue
        custom = figure.data[curve].customdata
        if custom is None or index >= len(custom):
            continue
        rows.append(np.asarray(custom[index][:3], dtype=float))
    if not rows:
        return None
    mean = np.mean(rows, axis=0)
    mean = np.clip(mean, 0.0, None)
    mean = mean / mean.sum()
    return tuple(float(round(v, 4)) for v in mean)


__all__ = [
    "composition_from_selection",
    "plot_mixture_gp",
    "plot_ternary",
    "plotly_mixture_ternary",
    "supported_mask",
    "to_cartesian",
]

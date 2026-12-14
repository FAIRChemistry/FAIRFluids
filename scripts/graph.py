from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

from fairfluids.console import wrote
from fairfluids.core import units
from fairfluids.core.lib import QuantityKind
from fairfluids.semantics import qudt

OUT_DIR = Path(__file__).resolve().parents[1] / "src" / "fairfluids" / "semantics"
OUT_DIR.mkdir(exist_ok=True)

# --- data ---
categories = [
    (
        "State variables",
        ["TEMPERATURE", "PRESSURE", "PARTIAL_PRESSURE", "VAPOR_PRESSURE"],
    ),
    (
        "Composition",
        [
            "MOLE_FRACTION",
            "MASS_FRACTION",
            "VOLUME_FRACTION",
            "MOLALITY",
            "MOLAR_CONCENTRATION",
            "MOLARITY",
            "MASS_CONCENTRATION",
        ],
    ),
    (
        "Volumetric",
        ["DENSITY", "MOLAR_VOLUME", "SPECIFIC_VOLUME", "ISOTHERMAL_COMPRESSIBILITY"],
    ),
    (
        "Transport",
        [
            "VISCOSITY",
            "KINEMATIC_VISCOSITY",
            "THERMAL_CONDUCTIVITY",
            "ELECTRICAL_CONDUCTIVITY",
            "DIFFUSION_COEFFICIENT",
            "SELF_DIFFUSION_COEFFICIENT",
        ],
    ),
    (
        "Thermodynamic",
        ["MOLAR_ENTROPY", "MOLAR_HEAT_CAPACITY", "SPECIFIC_HEAT_CAPACITY"],
    ),
    (
        "Interfacial / optical / acoustic",
        [
            "SURFACE_TENSION",
            "INTERFACIAL_TENSION",
            "REFRACTIVE_INDEX",
            "RELATIVE_PERMITTIVITY",
            "SPEED_OF_SOUND",
        ],
    ),
]
cat_colors = {
    "State variables": "#4C78A8",
    "Composition": "#F58518",
    "Volumetric": "#54A24B",
    "Transport": "#E45756",
    "Thermodynamic": "#B279A2",
    "Interfacial / optical / acoustic": "#72B7B2",
}

# Figure: A3 landscape for print quality
fig = plt.figure(figsize=(16.5, 11.7), dpi=300)  # A3 inches
fig.patch.set_facecolor("#FAFAFA")

# Title block
fig.text(
    0.5,
    0.975,
    "FAIRFluids semantics — QUDT crosswalk overview",
    ha="center",
    va="top",
    fontsize=22,
    fontweight="bold",
)
fig.text(
    0.5,
    0.955,
    "semantics/qudt.py  ·  verified by semantics/verify_qudt.py  ·  unit factors in semantics/qudt_units.json",
    ha="center",
    va="top",
    fontsize=11,
    color="#444",
)

# --- Top: pipeline strip ---
ax_pipe = fig.add_axes([0.05, 0.885, 0.9, 0.055])
ax_pipe.set_xlim(0, 10)
ax_pipe.set_ylim(0, 1)
ax_pipe.axis("off")
boxes = [
    (0.2, "FAIRFluidsDocument\n(JSON-LD v3.2)", "#E8EEF7"),
    (2.6, "semantics.qudt.apply()\nhoist @context + QUDT terms", "#FFF3E0"),
    (5.2, "QuantityKind values\n→ quantitykind:* IRIs", "#E8F5E9"),
    (7.8, "UnitDefinition.ucumCode\n→ unit:* IRIs", "#FCE4EC"),
]
for x, label, color in boxes:
    ax_pipe.add_patch(
        FancyBboxPatch(
            (x, 0.15),
            1.8,
            0.7,
            boxstyle="round,pad=0.03,rounding_size=0.08",
            facecolor=color,
            edgecolor="#666",
            linewidth=0.8,
        )
    )
    ax_pipe.text(x + 0.9, 0.5, label, ha="center", va="center", fontsize=9)
for x0, x1 in [(2.0, 2.6), (4.4, 5.2), (7.0, 7.8)]:
    ax_pipe.add_patch(
        FancyArrowPatch(
            (x0, 0.5),
            (x1, 0.5),
            arrowstyle="->",
            mutation_scale=12,
            color="#555",
            lw=1.2,
        )
    )

# --- Main: quantity kind crosswalk ---
ax_q = fig.add_axes([0.04, 0.08, 0.58, 0.78])
ax_q.set_xlim(0, 1)
ax_q.set_ylim(0, 1)
ax_q.axis("off")
ax_q.text(
    0.5,
    0.995,
    "QuantityKind crosswalk (FF2 enum → QUDT quantitykind)",
    ha="center",
    va="top",
    fontsize=14,
    fontweight="semibold",
)

y = 0.96
row_h = 0.028
for cat_name, members in categories:
    color = cat_colors[cat_name]
    ax_q.add_patch(
        FancyBboxPatch(
            (0.01, y - row_h * 0.15),
            0.98,
            row_h * len(members) + 0.025,
            boxstyle="round,pad=0.004",
            facecolor="white",
            edgecolor=color,
            linewidth=1.2,
            alpha=0.95,
        )
    )
    ax_q.text(0.02, y, cat_name, fontsize=9.5, fontweight="bold", color=color, va="top")
    y -= 0.035
    for m in members:
        if m not in qudt._QUANTITYKIND_LOCAL:
            continue
        qk_local = qudt._QUANTITYKIND_LOCAL[m]
        try:
            ff_val = QuantityKind[m].value
        except KeyError:
            ff_val = m.lower()
        approx = m in qudt.APPROXIMATE
        ax_q.text(0.04, y, ff_val, fontsize=8.5, va="center", family="monospace")
        ax_q.plot([0.42, 0.48], [y, y], color="#999", lw=0.8)
        ax_q.annotate(
            "",
            xy=(0.48, y),
            xytext=(0.42, y),
            arrowprops=dict(arrowstyle="->", color="#666", lw=0.8),
        )
        qk_label = f"quantitykind:{qk_local}" + ("  ≈" if approx else "")
        ax_q.text(
            0.50,
            y,
            qk_label,
            fontsize=8.5,
            va="center",
            family="monospace",
            color="#222",
        )
        y -= row_h
    y -= 0.012

ax_q.text(
    0.04,
    0.02,
    "≈  broader/uncertain QUDT match (see APPROXIMATE in qudt.py)",
    fontsize=8,
    color="#666",
)

# --- Right: units table + namespaces ---
ax_u = fig.add_axes([0.64, 0.38, 0.34, 0.48])
ax_u.axis("off")
ax_u.text(
    0.5,
    1.02,
    "UCUM → QUDT unit (SI reference units)",
    ha="center",
    va="bottom",
    fontsize=14,
    fontweight="semibold",
)

# The SI reference unit of every quantity, as the registry binds it.
rows = sorted({u: qudt.unit_iri(u) for u in units.SI_UNIT.values() if qudt.unit_iri(u)}.items())
col_labels = ["UCUM", "QUDT unit"]
cell_text = [[ucum, iri] for ucum, iri in rows]
table = ax_u.table(
    cellText=cell_text,
    colLabels=col_labels,
    loc="upper center",
    cellLoc="left",
    bbox=[0, 0, 1, 0.98],
)
table.auto_set_font_size(False)
table.set_fontsize(7.2)
table.scale(1, 1.15)
for (r, c), cell in table.get_celld().items():
    if r == 0:
        cell.set_facecolor("#4C78A8")
        cell.set_text_props(color="white", fontweight="bold")
    elif r % 2 == 0:
        cell.set_facecolor("#F5F5F5")
    cell.set_edgecolor("#DDD")
    if c == 0:
        cell.get_text().set_family("monospace")
    else:
        cell.get_text().set_family("monospace")

# namespaces box
ax_ns = fig.add_axes([0.64, 0.08, 0.34, 0.26])
ax_ns.axis("off")
ax_ns.text(
    0.5,
    0.98,
    "JSON-LD @context prefixes",
    ha="center",
    va="top",
    fontsize=14,
    fontweight="semibold",
)
ns_lines = [f"{p}: {iri}" for p, iri in qudt.PREFIXES.items()]
ax_ns.add_patch(
    FancyBboxPatch(
        (0, 0), 1, 1, boxstyle="round,pad=0.02", facecolor="white", edgecolor="#888"
    )
)
for i, line in enumerate(ns_lines):
    ax_ns.text(0.04, 0.82 - i * 0.14, line, fontsize=7.8, family="monospace", va="top")

# legend
legend_elems = [
    mpatches.Patch(facecolor=c, edgecolor=c, label=n) for n, c in cat_colors.items()
]
ax_q.legend(
    handles=legend_elems,
    loc="lower right",
    bbox_to_anchor=(0.98, 0.01),
    fontsize=7.5,
    framealpha=0.9,
    title="categories",
)

pdf_path = OUT_DIR / "qudt_crosswalk_overview.pdf"
svg_path = OUT_DIR / "qudt_crosswalk_overview.svg"
fig.savefig(pdf_path, bbox_inches="tight", facecolor=fig.get_facecolor())
fig.savefig(svg_path, bbox_inches="tight", facecolor=fig.get_facecolor())
plt.close(fig)
wrote(pdf_path, f" {pdf_path.stat().st_size}")
wrote(svg_path, f" {svg_path.stat().st_size}")

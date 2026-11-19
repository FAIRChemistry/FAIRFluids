"""End-to-end ingest composition tests on synthetic ThermoML fixtures.

Each test exercises one composition-encoding pattern from the corpus and asserts
the reconstructed mole fractions are correct and sum to 1 (never > 1).
"""

import pytest

from fairfluids.analysis import resolve
from fairfluids.ingest.thermoml import from_thermoml, ingest_thermoml
from fixtures_thermoml import Dataset, Term, write_thermoml

# Common compounds (nOrgNum, name, formula).
UREA = (1, "urea", "CH4N2O")
CHCL = (2, "choline chloride", "C5H14ClNO")
WATER = (3, "water", "H2O")
GLYCEROL = (4, "glycerol", "C3H8O3")
ETHANOL = (5, "ethanol", "C2H6O")


def _resolve(tmp_path, compounds, dataset):
    path = write_thermoml(tmp_path / "t.xml", compounds, [dataset])
    rd = resolve(from_thermoml(path), normalize_composition=True)
    return rd


def _composition(series):
    return {
        k.split("[")[1][:-1]: v
        for k, v in series.fixed.items()
        if k.startswith("mole_fraction")
    }


def _assert_never_over_one(rd):
    """Composition summing to > 1 is always a bug — guard every fixture with this."""
    for s in rd.series:
        comp = _composition(s)
        if comp:
            assert sum(comp.values()) <= 1.0 + 5e-3, f"{s.series_id}: Σ>1 {comp}"


# --- binary-solvent amount ratio (DES / reline) ------------------------------


def test_binary_solvent_ratio_with_water_diluent(tmp_path):
    rd = _resolve(
        tmp_path,
        [UREA, CHCL, WATER],
        Dataset(
            components=[1, 2, 3],
            solvents=[1, 2],
            constraints=[
                ("Pressure, kPa", None, 101.0),
                ("Solvent: Amount ratio of component to other component of binary solvent", 1, 2.0),
            ],
            variables=[Term("Temperature, K"), Term("Mole fraction", 3)],
            rows=[([298.15, 0.152], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    assert comp["water"] == pytest.approx(0.152, abs=1e-3)
    assert comp["choline_chloride"] == pytest.approx(0.848 / 3, abs=1e-3)
    assert comp["urea"] == pytest.approx(2 * 0.848 / 3, abs=1e-3)
    assert sum(comp.values()) == pytest.approx(1.0, abs=1e-3)
    _assert_never_over_one(rd)


def test_binary_solvent_ratio_pure_des(tmp_path):
    rd = _resolve(
        tmp_path,
        [UREA, CHCL],
        Dataset(
            components=[1, 2],
            solvents=[1, 2],
            constraints=[
                ("Solvent: Amount ratio of component to other component of binary solvent", 1, 2.0),
            ],
            variables=[Term("Temperature, K")],
            rows=[([298.15], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    assert comp["urea"] == pytest.approx(2 / 3, abs=1e-3)
    assert comp["choline_chloride"] == pytest.approx(1 / 3, abs=1e-3)


# --- solvent-basis mole fraction + diluent -----------------------------------


def test_solvent_basis_mole_fraction_scaled_by_diluent(tmp_path):
    # ChCl is 1/3 of the {urea, ChCl} solvent; water=0.1 total → solvent share 0.9.
    rd = _resolve(
        tmp_path,
        [UREA, CHCL, WATER],
        Dataset(
            components=[1, 2, 3],
            solvents=[1, 2],
            constraints=[("Solvent: Mole fraction", 2, 0.3333)],
            variables=[Term("Temperature, K"), Term("Mole fraction", 3)],
            rows=[([298.15, 0.1], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    assert comp["water"] == pytest.approx(0.1, abs=1e-3)
    assert comp["choline_chloride"] == pytest.approx(0.3333 * 0.9, abs=2e-3)
    assert comp["urea"] == pytest.approx(0.6667 * 0.9, abs=2e-3)
    assert sum(comp.values()) == pytest.approx(1.0, abs=1e-3)
    _assert_never_over_one(rd)


# --- solute/solvent ratios (binary; solvent inferred without <Solvent>) -------


def test_solute_solvent_amount_ratio_binary(tmp_path):
    rd = _resolve(
        tmp_path,
        [GLYCEROL, CHCL],
        Dataset(
            components=[4, 2],
            solvents=[2],
            constraints=[("Amount ratio of solute to solvent", 4, 2.0)],
            variables=[Term("Temperature, K")],
            rows=[([298.15], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    assert comp["glycerol"] == pytest.approx(2 / 3, abs=1e-3)
    assert comp["choline_chloride"] == pytest.approx(1 / 3, abs=1e-3)


def test_solute_solvent_mass_ratio_uses_offline_molar_mass(tmp_path):
    rd = _resolve(
        tmp_path,
        [GLYCEROL, CHCL],
        Dataset(
            components=[4, 2],
            solvents=[2],
            constraints=[("Mass ratio of solute to solvent", 4, 2.0)],
            variables=[Term("Temperature, K")],
            rows=[([298.15], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    assert sum(comp.values()) == pytest.approx(1.0, abs=1e-3)
    assert comp["glycerol"] > comp["choline_chloride"]  # mass ratio 2 → glycerol richer
    _assert_never_over_one(rd)


# --- mass fraction converted with offline molar mass -------------------------


def test_mass_fraction_ternary_offline_conversion(tmp_path):
    rd = _resolve(
        tmp_path,
        [WATER, ETHANOL, GLYCEROL],
        Dataset(
            components=[3, 5, 4],
            constraints=[("Temperature, K", None, 298.15)],
            variables=[Term("Mass fraction", 3), Term("Mass fraction", 5)],
            rows=[([0.4, 0.3], 1.0)],  # water 0.4, ethanol 0.3, glycerol 0.3 by mass
        ),
    )
    comp = _composition(rd.series[0])
    assert set(comp) == {"water", "ethanol", "glycerol"}
    assert sum(comp.values()) == pytest.approx(1.0, abs=1e-3)
    _assert_never_over_one(rd)


# --- plain mole fraction with one-missing completion -------------------------


def test_plain_mole_fraction_completion(tmp_path):
    rd = _resolve(
        tmp_path,
        [WATER, ETHANOL, GLYCEROL],
        Dataset(
            components=[3, 5, 4],
            constraints=[("Temperature, K", None, 298.15)],
            variables=[Term("Mole fraction", 3), Term("Mole fraction", 5)],
            rows=[([0.5, 0.2], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    assert comp["water"] == pytest.approx(0.5)
    assert comp["ethanol"] == pytest.approx(0.2)
    assert comp["glycerol"] == pytest.approx(0.3)


# --- under-determined: never invent, never exceed 1 --------------------------


def test_underdetermined_ternary_stays_partial(tmp_path):
    # Only 1 of 3 mole fractions given: the split of the remainder is unknowable.
    rd = _resolve(
        tmp_path,
        [WATER, ETHANOL, GLYCEROL],
        Dataset(
            components=[3, 5, 4],
            constraints=[("Temperature, K", None, 298.15)],
            variables=[Term("Mole fraction", 3)],
            rows=[([0.722], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    # The pipeline must not fabricate the missing split, and must never exceed 1.
    assert comp.get("water") == pytest.approx(0.722, abs=1e-3)
    assert sum(comp.values()) <= 1.0 + 1e-3


# --- provenance --------------------------------------------------------------


def test_ratio_derivation_records_provenance(tmp_path):
    path = write_thermoml(
        tmp_path / "t.xml",
        [UREA, CHCL, WATER],
        [
            Dataset(
                components=[1, 2, 3],
                solvents=[1, 2],
                constraints=[
                    ("Solvent: Amount ratio of component to other component of binary solvent", 1, 2.0),
                ],
                variables=[Term("Temperature, K"), Term("Mole fraction", 3)],
                rows=[([298.15, 0.152], 1.0)],
            )
        ],
    )
    doc = from_thermoml(path)
    entries = doc.dataset[0].series[0].condition
    comp = next(c.composition for c in entries if c.composition is not None)
    by_id = {e.compoundID: e for e in comp.entry}
    assert by_id["urea"].sourceBasis == "binary_solvent_amount_ratio"
    assert by_id["urea"].sourceValue == pytest.approx(2.0)
    # The directly-reported diluent carries no derived-source tag.
    assert by_id["water"].sourceBasis is None


# --- closure marker (validator hand-off) -------------------------------------


def _first_composition(doc):
    for c in doc.dataset[0].series[0].condition:
        if c.composition is not None:
            return c.composition
    return None


def test_complete_binary_has_no_closure_marker(tmp_path):
    """A fully-determined composition (Σ=1) leaves closure absent (= COMPLETE)."""
    path = write_thermoml(
        tmp_path / "t.xml",
        [UREA, WATER],
        [
            Dataset(
                components=[1, 3],
                solvents=[3],
                constraints=[("Mole fraction", 1, 0.3)],  # binary: water = 1-0.3
                variables=[Term("Temperature, K"), Term("Mass density, kg/m3")],
                rows=[([298.15], 1000.0)],
            )
        ],
    )
    comp = _first_composition(from_thermoml(path))
    assert comp is not None
    assert comp.closure is None
    assert sum(e.value for e in comp.entry) == pytest.approx(1.0)


def test_under_determined_ternary_marks_closure_and_validates_as_info(tmp_path):
    """Only 1 of 3 mole fractions reported → Σ<1, closure=UNDER_DETERMINED,
    and the validator grades it INFO (not ERROR)."""
    from fairfluids.core.lib import CompositionClosure
    from fairfluids.validation import validate

    path = write_thermoml(
        tmp_path / "t.xml",
        [UREA, CHCL, WATER],
        [
            Dataset(
                components=[1, 2, 3],
                solvents=[1, 2],
                constraints=[("Mole fraction", 3, 0.3)],  # 2 components missing
                variables=[Term("Temperature, K"), Term("Mass density, kg/m3")],
                rows=[([298.15], 1000.0)],
            )
        ],
    )
    doc = from_thermoml(path)
    comp = _first_composition(doc)
    assert comp.closure is CompositionClosure.UNDER_DETERMINED
    assert sum(e.value for e in comp.entry) < 1.0

    report = validate(doc)
    cmp = [i for i in report if i.code == "CMP001"]
    assert cmp and cmp[0].severity.name == "INFO"
    assert report.ok()


# --- dimension metadata the validator requires (SS002 / SS004) ---------------


def test_excess_quantity_gets_reference_state(tmp_path):
    """Excess properties must carry a referenceState (R3.6 / rule SS004)."""
    from fairfluids.validation import validate

    path = write_thermoml(
        tmp_path / "t.xml",
        [UREA, WATER],
        [
            Dataset(
                components=[1, 3],
                solvents=[3],
                property_name="Excess molar volume, m3/mol",
                property_group="VolumetricProp",
                constraints=[("Mole fraction", 1, 0.3)],
                variables=[Term("Temperature, K")],
                rows=[([298.15], -1e-7)],
            )
        ],
    )
    doc = from_thermoml(path)
    out = doc.dataset[0].series and doc.stateSpace[0].outputDimension[0]
    assert out.quantity.value == "excess_molar_volume"
    assert out.referenceState is not None
    assert out.referenceState.standardState == "ideal mixture"
    assert "SS004" not in {i.code for i in validate(doc)}


def test_self_diffusion_applies_to_sole_component(tmp_path):
    """Self-diffusion in a pure liquid gets appliesTo from the sole component
    even though ThermoML tags no compound (rule SS002)."""
    from fairfluids.validation import validate

    path = write_thermoml(
        tmp_path / "t.xml",
        [WATER],
        [
            Dataset(
                components=[3],
                property_name="Self-diffusion coefficient, m2/s",
                property_group="TransportProp",
                variables=[Term("Temperature, K")],
                rows=[([298.15], 2.3e-9)],
            )
        ],
    )
    doc = from_thermoml(path)
    out = doc.stateSpace[0].outputDimension[0]
    assert out.quantity.value == "self_diffusion_coefficient"
    assert out.appliesTo == "water"
    assert "SS002" not in {i.code for i in validate(doc)}


# --- unresolvable compositions are dropped; fractions never go scalar --------


def test_mixed_basis_composition_drops_series(tmp_path):
    """A mixed reported basis (mass fraction + molality) cannot be expressed as
    mole fractions -> the series is dropped, not kept in a foreign basis."""
    NACL = (2, "sodium chloride", "ClNa")
    path = write_thermoml(
        tmp_path / "t.xml",
        [UREA, NACL, WATER],
        [
            Dataset(
                components=[1, 2, 3],
                solvents=[3],
                constraints=[("Mass fraction", 1, 0.2), ("Molality, mol/kg", 2, 1.5)],
                variables=[Term("Temperature, K")],
                rows=[([298.15], 1.0)],
            )
        ],
    )
    doc, report = ingest_thermoml(path, validate=False)
    # unresolvable -> dropped, and the dataset with it: no empty shell, but an
    # account of what was lost and why
    assert doc.dataset == []
    assert [d.reason for d in report.series_dropped] == ["mixed_basis"]
    assert [d.reason for d in report.datasets_dropped] == ["all_series_dropped"]


def test_no_scalar_fraction_conditions_emitted(tmp_path):
    """Fractions live only inside a mole-fraction Composition, never as a
    stand-alone scalar Condition (regression: the old mixed-basis warning source)."""
    path = write_thermoml(
        tmp_path / "t.xml",
        [UREA, WATER],
        [
            Dataset(
                components=[1, 3],
                solvents=[3],
                constraints=[("Mass fraction", 1, 0.3)],
                variables=[Term("Temperature, K"), Term("Mass density, kg/m3")],
                rows=[([298.15], 1000.0)],
            )
        ],
    )
    doc = from_thermoml(path)
    fraction_quantities = {"mole_fraction", "mass_fraction", "volume_fraction"}
    for ds in doc.dataset:
        for s in ds.series:
            for c in s.condition:
                q = c.quantity.value if c.quantity else None
                assert q not in fraction_quantities, f"scalar fraction condition: {q}"


def test_binary_solvent_ratio_with_nonwater_solute_diluent(tmp_path):
    """Ternary: binary solvent A:B by amount ratio, plus a solute given by mole
    fraction (the CO2-in-IL+methanol pattern). The partner is picked by <Solvent>
    membership, so the composition sums to 1 (regression for the ratio blow-up)."""
    A = (1, "methanol", "CH4O")
    B = (2, "1-hexyl-3-methylimidazolium tetrafluoroborate", "C10H19BF4N2")
    S = (3, "carbon dioxide", "CO2")
    path = write_thermoml(
        tmp_path / "t.xml",
        [A, B, S],
        [
            Dataset(
                components=[1, 2, 3],
                solvents=[1, 2],
                constraints=[
                    ("Solvent: Amount ratio of component to other component of binary solvent", 1, 19.0),
                ],
                variables=[Term("Temperature, K"), Term("Mole fraction", 3)],
                rows=[([298.15, 0.6525], 1.0)],
            )
        ],
    )
    from fairfluids.validation import validate

    doc = from_thermoml(path)
    comp = next(c.composition for c in doc.dataset[0].series[0].condition if c.composition)
    x = {e.compoundID: e.value for e in comp.entry}
    x_b = (1 - 0.6525) / (19 + 1)
    assert x["methanol"] == pytest.approx(19 * x_b, rel=1e-9)
    assert x["carbon_dioxide"] == pytest.approx(0.6525, rel=1e-9)
    assert sum(x.values()) == pytest.approx(1.0)
    assert "CMP001" not in {i.code for i in validate(doc)}


def test_oversaturated_composition_drops_series(tmp_path):
    """Two total-basis mole fractions summing to > 1 (an unlabelled solvent-basis
    fraction combined with a total one, ambiguous without <Solvent> info) is an
    impossible composition -> the series is dropped, never stored as Σ>1."""
    A = (6, "tetrahydrofuran", "C4H8O")
    B = (1, "1-ethyl-3-methylimidazolium tetrafluoroborate", "C6H11BF4N2")
    path = write_thermoml(
        tmp_path / "t.xml",
        [A, B, WATER],
        [
            Dataset(
                components=[6, 1, 3],
                constraints=[("Mole fraction", 6, 0.887), ("Mole fraction", 1, 0.3)],
                variables=[Term("Temperature, K")],
                rows=[([298.15], 1.0)],
            )
        ],
    )
    doc, report = ingest_thermoml(path, validate=False)
    assert doc.dataset == []  # Σ=1.187 → dropped, and reported
    assert report.series_dropped and report.lost_anything


def test_solubility_output_infers_solute_appliesto(tmp_path):
    """A component-specific *output* (molality solubility) the source leaves
    untagged gets appliesTo inferred from <Solvent> membership: the single
    non-solvent component is the measured solute (rule SS002)."""
    from fairfluids.validation import validate

    LICL = (2, "lithium chloride", "ClLi")
    path = write_thermoml(
        tmp_path / "t.xml",
        [LICL, WATER],
        [
            Dataset(
                components=[2, 3],
                solvents=[3],  # water is the solvent → LiCl is the solute
                property_name="Molality, mol/kg",
                property_group="BioProperties",
                variables=[Term("Temperature, K")],
                rows=[([298.15], 5.0)],
            )
        ],
    )
    doc = from_thermoml(path)
    out = doc.stateSpace[0].outputDimension[0]
    assert out.quantity.value == "molality"
    assert out.appliesTo == "lithium_chloride"
    assert "SS002" not in {i.code for i in validate(doc)}


# --- Bug 2: out-of-scope process-state composition is disregarded by default -


def test_initial_final_solute_composition_is_disregarded(tmp_path):
    """"Initial/Final … of solute" is a process-state composition, not the
    equilibrium composition this model targets. By default the dataset is
    disregarded (no fabricated composition); the opt-in flag resolves it."""
    from fairfluids.ingest.thermoml import parse
    from fairfluids.ingest.thermoml.builder import build_document

    path = write_thermoml(
        tmp_path / "t.xml",
        [UREA, WATER],
        [
            Dataset(
                components=[1, 3],
                solvents=[3],
                variables=[
                    Term("Temperature, K"),
                    Term("Final mole fraction of solute", 1),
                ],
                rows=[([298.15, 0.2], 1.0)],
            )
        ],
    )
    raw = parse(path)

    # Default: the dataset carries an out-of-scope composition → disregarded.
    doc = build_document(raw)
    assert doc.dataset == []

    # Opt-in: resolve the process-state term via its underlying basis. Urea at
    # x=0.2 (mole fraction), water completes to 0.8.
    doc2 = build_document(raw, resolve_nonequilibrium_composition=True)
    assert len(doc2.dataset) == 1
    series = doc2.dataset[0].series[0]
    comp = next(c.composition for c in series.condition if c.composition is not None)
    fracs = {e.compoundID: e.value for e in comp.entry}
    assert fracs["urea"] == pytest.approx(0.2)
    assert fracs["water"] == pytest.approx(0.8)
    assert sum(fracs.values()) == pytest.approx(1.0)


# --- amount-per-mass composition (mol/kg, not molality) ----------------------

NACL = (6, "sodium chloride", "ClNa")


def test_solute_per_solution_mass_binary(tmp_path):
    """`Ratio of amount of solute to mass of solution, mol/kg` — solute per kg of
    solution, one implied solvent. Resolves with molar masses only (no density)."""
    rd = _resolve(
        tmp_path,
        [NACL, WATER],
        Dataset(
            components=[6, 3],
            variables=[
                Term("Temperature, K"),
                Term("Ratio of amount of solute to mass of solution, mol/kg", 6),
            ],
            rows=[([298.15, 2.0], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    n_s = 2.0
    n_w = (1000.0 - 2.0 * 58.44) / 18.015
    assert comp["sodium_chloride"] == pytest.approx(n_s / (n_s + n_w), abs=1e-4)
    assert sum(comp.values()) == pytest.approx(1.0, abs=1e-3)
    _assert_never_over_one(rd)


def test_solute_per_solution_mass_mixed_with_mole_fraction(tmp_path):
    """b_soln solute + a total-basis mole fraction + one unknown component (the
    corpus `{b_soln, x}` pattern) resolves with molar masses (|U|=1)."""
    rd = _resolve(
        tmp_path,
        [NACL, WATER, GLYCEROL],
        Dataset(
            components=[6, 3, 4],
            variables=[
                Term("Temperature, K"),
                Term("Ratio of amount of solute to mass of solution, mol/kg", 6),
                Term("Mole fraction", 3),
            ],
            rows=[([298.15, 1.0, 0.5], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    m = {"sodium_chloride": 58.44, "water": 18.015, "glycerol": 92.09}
    denom = 1.0 + 1.0 * (m["glycerol"] - m["sodium_chloride"]) / 1000.0
    mbar = (0.5 * m["water"] + m["glycerol"] * 0.5) / denom
    assert comp["sodium_chloride"] == pytest.approx(1.0 * mbar / 1000.0, abs=1e-4)
    assert comp["water"] == pytest.approx(0.5, abs=1e-4)
    assert sum(comp.values()) == pytest.approx(1.0, abs=1e-3)
    _assert_never_over_one(rd)


def test_solvent_amount_per_solvent_mass_ternary(tmp_path):
    """`Solvent: Ratio of amount of component to mass of solvent, mol/kg` (urea per
    kg solvent) + molality NaCl solute → overall mole fractions. Binary solvent."""
    rd = _resolve(
        tmp_path,
        [UREA, WATER, NACL],
        Dataset(
            components=[1, 3, 6],
            solvents=[1, 3],  # urea + water form the solvent
            variables=[
                Term("Temperature, K"),
                Term("Solvent: Ratio of amount of component to mass of solvent, mol/kg", 1),
                Term("Molality, mol/kg", 6),
            ],
            rows=[([298.15, 3.0, 2.0], 1.0)],
        ),
    )
    comp = _composition(rd.series[0])
    # solvent-internal mole fractions from urea = 3 mol/kg-solvent
    y_u = 3.0 / (3.0 + (1000.0 - 3.0 * 60.06) / 18.015)
    y_w = 1.0 - y_u
    mean_m = y_u * 60.06 + y_w * 18.015
    n_solv = 1000.0 / mean_m           # mol solvent per kg solvent
    n_u, n_w, n_s = y_u * n_solv, y_w * n_solv, 2.0
    tot = n_u + n_w + n_s
    assert comp["urea"] == pytest.approx(n_u / tot, abs=1e-4)
    assert comp["sodium_chloride"] == pytest.approx(n_s / tot, abs=1e-4)
    assert sum(comp.values()) == pytest.approx(1.0, abs=1e-3)
    _assert_never_over_one(rd)

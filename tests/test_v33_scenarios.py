"""Scenario gate for schema v3.3 (Projects/10-schema-v3.3-lossless.md).

One constructed document per closed gap of the v3.2 audit. Three stages:

* **construct** — builds via ``core.lib`` and survives a JSON round-trip.
  Must pass from the Phase 1 regeneration onward.
* **validate** — ``validate()`` reports no ERROR (and the one negative
  variant reports one). Hard requirement since the Phase 2 rules landed.
* **dataframe** — ``to_dataframe`` surfaces the new semantics. xfail
  until the Phase 4 consumer work lands.

The builders double as reference documents for what each v3.3 feature
is *for* — keep them realistic, they are the definition of "lossless".
"""

from __future__ import annotations

import pytest

from fairfluids.core.lib import (
    Component,
    Composition,
    CompositionClosure,
    CompositionEntry,
    CompositionType,
    Compound,
    Condition,
    CorrelationScope,
    DataPoint,
    DataSet,
    Derivation,
    Dimension,
    DimensionValue,
    EvaluationType,
    FAIRFluidsDocument,
    FittedModel,
    FittedParameter,
    KeyValue,
    Method,
    MethodType,
    ModelVariable,
    MolarBasis,
    MolarBasisConstituent,
    OperationType,
    Phase,
    QuantityKind,
    ReferenceState,
    Series,
    StateConstraint,
    StateSpace,
    System,
    Uncertainty,
    UncertaintyComponent,
    UncertaintyType,
    UnitDefinition,
    VariableRole,
    WaterBasis,
)
from fairfluids.validation import Severity, validate
from fairfluids.viz import to_dataframe, uncertainty_budget

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _u(code: str) -> UnitDefinition:
    return UnitDefinition(ucumCode=code)


def _roundtrip(doc: FAIRFluidsDocument) -> FAIRFluidsDocument:
    """Serialize and re-parse; the document must survive losslessly."""
    return FAIRFluidsDocument.model_validate_json(doc.model_dump_json())


def _errors(doc: FAIRFluidsDocument):
    report = validate(doc.model_dump(mode="json", exclude_none=True))
    return [i for i in report if i.severity is Severity.ERROR]


# ---------------------------------------------------------------------------
# Scenario 1 (D6) — fixed measurement parameters live in Method.parameter
# ---------------------------------------------------------------------------


def scenario_1() -> FAIRFluidsDocument:
    """n at a fixed wavelength + η at a fixed shear rate, same T-scan.

    The wavelength belongs to the refractometry method, the shear rate to
    the rheometry method; both reach their axis via Dimension.methodID.
    """
    return FAIRFluidsDocument(
        documentID="s1_method_parameters",
        version="3.3",
        compound=[Compound(compoundID="chcl"), Compound(compoundID="glycerol")],
        system=[
            System(
                systemID="glyceline",
                component=[
                    Component(compoundID="chcl"),
                    Component(compoundID="glycerol"),
                ],
            )
        ],
        method=[
            Method(
                methodID="m_refr",
                type=MethodType.EXPERIMENTAL,
                name="Abbe refractometer",
                parameter=[
                    KeyValue(
                        name="wavelength",
                        value="589.3",
                        numericValue=589.3,
                        unit=_u("nm"),
                    )
                ],
            ),
            Method(
                methodID="m_rheo",
                type=MethodType.EXPERIMENTAL,
                name="rotational rheometer",
                parameter=[
                    KeyValue(
                        name="shear_rate",
                        value="100",
                        numericValue=100.0,
                        unit=_u("1/s"),
                    )
                ],
            ),
        ],
        stateSpace=[
            StateSpace(
                stateSpaceID="ss1",
                inputDimension=[
                    Dimension(dimensionID="t", quantity=QuantityKind.TEMPERATURE, unit=_u("K")),
                    Dimension(
                        dimensionID="x_chcl",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="chcl",
                    ),
                    Dimension(
                        dimensionID="x_gly",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="glycerol",
                    ),
                ],
                outputDimension=[
                    Dimension(
                        dimensionID="n",
                        quantity=QuantityKind.REFRACTIVE_INDEX,
                        unit=_u("1"),
                        methodID="m_refr",
                    ),
                    Dimension(
                        dimensionID="eta",
                        quantity=QuantityKind.VISCOSITY,
                        unit=_u("mPa.s"),
                        methodID="m_rheo",
                    ),
                ],
            )
        ],
        dataset=[
            DataSet(
                datasetID="d1",
                systemID="glyceline",
                stateSpaceID="ss1",
                series=[
                    Series(
                        seriesID="s1a",
                        phase=Phase.LIQUID,
                        condition=[
                            Condition(
                                conditionID="c_x",
                                composition=Composition(
                                    type=CompositionType.MOLE_FRACTION,
                                    entry=[
                                        CompositionEntry(
                                            compoundID="chcl",
                                            value=0.3333,
                                            dimensionID="x_chcl",
                                        ),
                                        CompositionEntry(
                                            compoundID="glycerol",
                                            value=0.6667,
                                            dimensionID="x_gly",
                                        ),
                                    ],
                                ),
                            ),
                            Condition(
                                conditionID="c_p",
                                quantity=QuantityKind.PRESSURE,
                                value=101.325,
                                unit=_u("kPa"),
                            ),
                        ],
                        datapoint=[
                            DataPoint(
                                datapointID="s1a_p1",
                                inputValue=[DimensionValue(dimensionID="t", value=298.15)],
                                outputValue=[
                                    DimensionValue(dimensionID="n", value=1.4846),
                                    DimensionValue(dimensionID="eta", value=281.0),
                                ],
                            ),
                            DataPoint(
                                datapointID="s1a_p2",
                                inputValue=[DimensionValue(dimensionID="t", value=308.15)],
                                outputValue=[
                                    DimensionValue(dimensionID="n", value=1.4812),
                                    DimensionValue(dimensionID="eta", value=152.0),
                                ],
                            ),
                        ],
                    )
                ],
            )
        ],
    )


def test_s1_constructs():
    doc = _roundtrip(scenario_1())
    m = {m.methodID: m for m in doc.method}
    assert m["m_refr"].parameter[0].numericValue == 589.3
    assert m["m_refr"].parameter[0].unit.ucumCode == "nm"
    assert m["m_rheo"].parameter[0].name == "shear_rate"


# ---------------------------------------------------------------------------
# Scenario 2 (D6) — a genuinely scanned measurement parameter is an axis
# ---------------------------------------------------------------------------


def scenario_2() -> FAIRFluidsDocument:
    """Dispersion curve n(λ) at fixed T: WAVELENGTH as input dimension."""
    return FAIRFluidsDocument(
        documentID="s2_wavelength_axis",
        version="3.3",
        compound=[Compound(compoundID="water")],
        system=[System(systemID="pure_water", component=[Component(compoundID="water")])],
        stateSpace=[
            StateSpace(
                stateSpaceID="ss2",
                inputDimension=[
                    Dimension(
                        dimensionID="lam",
                        quantity=QuantityKind.WAVELENGTH,
                        unit=_u("nm"),
                    )
                ],
                outputDimension=[
                    Dimension(dimensionID="n", quantity=QuantityKind.REFRACTIVE_INDEX, unit=_u("1"))
                ],
            )
        ],
        dataset=[
            DataSet(
                datasetID="d2",
                systemID="pure_water",
                stateSpaceID="ss2",
                series=[
                    Series(
                        seriesID="s2a",
                        phase=Phase.LIQUID,
                        condition=[
                            Condition(
                                conditionID="c_t",
                                quantity=QuantityKind.TEMPERATURE,
                                value=293.15,
                                unit=_u("K"),
                            )
                        ],
                        datapoint=[
                            DataPoint(
                                datapointID=f"s2a_p{i}",
                                inputValue=[DimensionValue(dimensionID="lam", value=lam)],
                                outputValue=[DimensionValue(dimensionID="n", value=n)],
                            )
                            for i, (lam, n) in enumerate(
                                [(450.0, 1.3406), (550.0, 1.3335), (650.0, 1.3314)], 1
                            )
                        ],
                    )
                ],
            )
        ],
    )


def test_s2_constructs():
    doc = _roundtrip(scenario_2())
    dim = doc.stateSpace[0].inputDimension[0]
    assert dim.quantity is QuantityKind.WAVELENGTH


# ---------------------------------------------------------------------------
# Scenario 3 (D9) — pseudo-binary molar basis
# ---------------------------------------------------------------------------


def scenario_3() -> FAIRFluidsDocument:
    """V^E of (DES + water) where one mole of DES = ChCl + 2 glycerol."""
    des_basis = MolarBasis(
        description="one mole of DES = 1 ChCl + 2 glycerol (pseudo-binary basis)",
        constituent=[
            MolarBasisConstituent(compoundID="chcl", stoichiometricCoefficient=1.0),
            MolarBasisConstituent(compoundID="glycerol", stoichiometricCoefficient=2.0),
        ],
    )
    return FAIRFluidsDocument(
        documentID="s3_pseudo_binary",
        version="3.3",
        compound=[
            Compound(compoundID="chcl"),
            Compound(compoundID="glycerol"),
            Compound(compoundID="water"),
        ],
        system=[
            System(
                systemID="glyceline_water",
                component=[
                    Component(compoundID="chcl"),
                    Component(compoundID="glycerol"),
                    Component(compoundID="water"),
                ],
            )
        ],
        stateSpace=[
            StateSpace(
                stateSpaceID="ss3",
                inputDimension=[
                    Dimension(
                        dimensionID="x_w",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="water",
                        molarBasis=des_basis,
                    )
                ],
                outputDimension=[
                    Dimension(
                        dimensionID="vexc",
                        quantity=QuantityKind.EXCESS_MOLAR_VOLUME,
                        unit=_u("cm3/mol"),
                        molarBasis=des_basis,
                        referenceState=ReferenceState(
                            temperature=298.15,
                            temperatureUnit=_u("K"),
                            standardState="pure liquids; DES counted as one mole",
                        ),
                    )
                ],
            )
        ],
        dataset=[
            DataSet(
                datasetID="d3",
                systemID="glyceline_water",
                stateSpaceID="ss3",
                series=[
                    Series(
                        seriesID="s3a",
                        phase=Phase.LIQUID,
                        datapoint=[
                            DataPoint(
                                datapointID=f"s3a_p{i}",
                                inputValue=[DimensionValue(dimensionID="x_w", value=x)],
                                outputValue=[DimensionValue(dimensionID="vexc", value=v)],
                            )
                            for i, (x, v) in enumerate(
                                [(0.2, -0.112), (0.5, -0.233), (0.8, -0.151)], 1
                            )
                        ],
                    )
                ],
            )
        ],
    )


def test_s3_constructs():
    doc = _roundtrip(scenario_3())
    out = doc.stateSpace[0].outputDimension[0]
    assert out.molarBasis.constituent[1].stoichiometricCoefficient == 2.0
    assert out.molarBasis.constituent[0].compoundID == "chcl"
    assert doc.stateSpace[0].inputDimension[0].molarBasis is not None


# ---------------------------------------------------------------------------
# Scenario 4 (D10) — nominal vs. water-corrected composition
# ---------------------------------------------------------------------------


def scenario_4() -> FAIRFluidsDocument:
    """The same reline sample, once as weighed and once KF-corrected."""
    space = StateSpace(
        stateSpaceID="ss4",
        inputDimension=[
            Dimension(dimensionID="t", quantity=QuantityKind.TEMPERATURE, unit=_u("K")),
            Dimension(
                dimensionID="x_chcl",
                quantity=QuantityKind.MOLE_FRACTION,
                unit=_u("1"),
                appliesTo="chcl",
            ),
            Dimension(
                dimensionID="x_urea",
                quantity=QuantityKind.MOLE_FRACTION,
                unit=_u("1"),
                appliesTo="urea",
            ),
            Dimension(
                dimensionID="x_water",
                quantity=QuantityKind.MOLE_FRACTION,
                unit=_u("1"),
                appliesTo="water",
            ),
        ],
        outputDimension=[
            Dimension(dimensionID="rho", quantity=QuantityKind.DENSITY, unit=_u("kg/m3"))
        ],
    )

    def point(sid: str, rho: float) -> DataPoint:
        return DataPoint(
            datapointID=f"{sid}_p1",
            inputValue=[DimensionValue(dimensionID="t", value=298.15)],
            outputValue=[DimensionValue(dimensionID="rho", value=rho)],
        )

    nominal = Series(
        seriesID="s4_nominal",
        phase=Phase.LIQUID,
        condition=[
            Condition(
                conditionID="c_x",
                composition=Composition(
                    type=CompositionType.MOLE_FRACTION,
                    waterBasis=WaterBasis.NOMINAL,
                    entry=[
                        CompositionEntry(compoundID="chcl", value=0.3333, dimensionID="x_chcl"),
                        CompositionEntry(compoundID="urea", value=0.6667, dimensionID="x_urea"),
                    ],
                ),
            )
        ],
        datapoint=[point("s4_nominal", 1197.4)],
    )
    corrected = Series(
        seriesID="s4_corrected",
        phase=Phase.LIQUID,
        condition=[
            Condition(
                conditionID="c_x",
                composition=Composition(
                    type=CompositionType.MOLE_FRACTION,
                    waterBasis=WaterBasis.WATER_INCLUDED,
                    entry=[
                        CompositionEntry(compoundID="chcl", value=0.3267, dimensionID="x_chcl"),
                        CompositionEntry(compoundID="urea", value=0.6533, dimensionID="x_urea"),
                        CompositionEntry(
                            compoundID="water",
                            value=0.0200,
                            dimensionID="x_water",
                            sourceBasis="water_content_mass",
                            sourceValue=0.003,
                            sourceUnit=_u("1"),
                        ),
                    ],
                ),
            )
        ],
        datapoint=[point("s4_corrected", 1196.8)],
    )
    return FAIRFluidsDocument(
        documentID="s4_water_basis",
        version="3.3",
        compound=[
            Compound(compoundID="chcl"),
            Compound(compoundID="urea"),
            Compound(compoundID="water"),
        ],
        system=[
            System(
                systemID="reline",
                component=[
                    Component(compoundID="chcl"),
                    Component(compoundID="urea"),
                    Component(compoundID="water"),
                ],
            )
        ],
        stateSpace=[space],
        dataset=[
            DataSet(
                datasetID="d4",
                systemID="reline",
                stateSpaceID="ss4",
                series=[nominal, corrected],
            )
        ],
    )


def test_s4_constructs():
    doc = _roundtrip(scenario_4())
    comps = [
        s.condition[0].composition for ds in doc.dataset for s in ds.series
    ]
    assert comps[0].waterBasis is WaterBasis.NOMINAL
    assert comps[1].waterBasis is WaterBasis.WATER_INCLUDED
    water = comps[1].entry[2]
    assert water.sourceBasis == "water_content_mass"


# ---------------------------------------------------------------------------
# Scenario 5 (D7) — uncertainty budget with correlation scopes
# ---------------------------------------------------------------------------


def scenario_5() -> FAIRFluidsDocument:
    """ρ and η with a shared per-series 'composition' error source,
    a dataset-wide densimeter calibration, and a relative u on η."""
    shared = dict(
        name="composition",
        description="gravimetric preparation of the sample",
        relativeValue=0.001,
        evaluationType=EvaluationType.TYPE_B,
        correlationScope=CorrelationScope.SERIES,
    )
    rho_dim = Dimension(
        dimensionID="rho",
        quantity=QuantityKind.DENSITY,
        unit=_u("kg/m3"),
        uncertaintyComponent=[
            UncertaintyComponent(
                name="calibration",
                description="densimeter calibration certificate",
                value=0.05,
                type=UncertaintyType.STANDARD_UNCERTAINTY,
                evaluationType=EvaluationType.TYPE_B,
                correlationScope=CorrelationScope.DATASET,
            ),
            UncertaintyComponent(**shared),
            UncertaintyComponent(
                name="repeatability",
                value=0.02,
                evaluationType=EvaluationType.TYPE_A,
                correlationScope=CorrelationScope.POINT,
            ),
        ],
    )
    eta_dim = Dimension(
        dimensionID="eta",
        quantity=QuantityKind.VISCOSITY,
        unit=_u("mPa.s"),
        uncertaintyComponent=[
            UncertaintyComponent(**shared),
            UncertaintyComponent(
                name="repeatability",
                relativeValue=0.005,
                evaluationType=EvaluationType.TYPE_A,
                correlationScope=CorrelationScope.POINT,
            ),
        ],
    )
    return FAIRFluidsDocument(
        documentID="s5_uncertainty_budget",
        version="3.3",
        compound=[Compound(compoundID="chcl"), Compound(compoundID="glycerol")],
        system=[
            System(
                systemID="glyceline",
                component=[Component(compoundID="chcl"), Component(compoundID="glycerol")],
            )
        ],
        stateSpace=[
            StateSpace(
                stateSpaceID="ss5",
                inputDimension=[
                    Dimension(dimensionID="t", quantity=QuantityKind.TEMPERATURE, unit=_u("K")),
                    Dimension(
                        dimensionID="x_chcl",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="chcl",
                    ),
                    Dimension(
                        dimensionID="x_gly",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="glycerol",
                    ),
                ],
                outputDimension=[rho_dim, eta_dim],
            )
        ],
        dataset=[
            DataSet(
                datasetID="d5",
                systemID="glyceline",
                stateSpaceID="ss5",
                series=[
                    Series(
                        seriesID="s5a",
                        phase=Phase.LIQUID,
                        condition=[
                            Condition(
                                conditionID="c_x",
                                composition=Composition(
                                    type=CompositionType.MOLE_FRACTION,
                                    entry=[
                                        CompositionEntry(
                                            compoundID="chcl", value=0.3333, dimensionID="x_chcl"
                                        ),
                                        CompositionEntry(
                                            compoundID="glycerol", value=0.6667, dimensionID="x_gly"
                                        ),
                                    ],
                                ),
                            )
                        ],
                        datapoint=[
                            DataPoint(
                                datapointID="s5a_p1",
                                inputValue=[DimensionValue(dimensionID="t", value=298.15)],
                                outputValue=[
                                    DimensionValue(
                                        dimensionID="rho",
                                        value=1191.8,
                                        uncertainty=Uncertainty(value=0.06),
                                    ),
                                    DimensionValue(
                                        dimensionID="eta",
                                        value=281.0,
                                        uncertainty=Uncertainty(
                                            relativeValue=0.02,
                                            type=UncertaintyType.STANDARD_UNCERTAINTY,
                                        ),
                                    ),
                                ],
                            )
                        ],
                    )
                ],
            )
        ],
    )


def test_s5_constructs():
    doc = _roundtrip(scenario_5())
    rho, eta = doc.stateSpace[0].outputDimension
    assert rho.uncertaintyComponent[0].correlationScope is CorrelationScope.DATASET
    assert rho.uncertaintyComponent[2].correlationScope is CorrelationScope.POINT
    # correlation key: same (name, scope) on both axes = same error source
    key = lambda c: (c.name, c.correlationScope)  # noqa: E731
    shared_rho = {key(c) for c in rho.uncertaintyComponent}
    shared_eta = {key(c) for c in eta.uncertaintyComponent}
    assert ("composition", CorrelationScope.SERIES) in shared_rho & shared_eta
    eta_u = doc.dataset[0].series[0].datapoint[0].outputValue[1].uncertainty
    assert eta_u.relativeValue == 0.02 and eta_u.value is None


# ---------------------------------------------------------------------------
# Scenario 6 (D8) — per-column derivation: ρ measured, V^E computed
# ---------------------------------------------------------------------------


def scenario_6() -> FAIRFluidsDocument:
    """One table row holds measured ρ and derived V^E; only the V^E
    column is non-primary, via Dimension.derivationID + sourceDimension."""
    return FAIRFluidsDocument(
        documentID="s6_column_derivation",
        version="3.3",
        compound=[Compound(compoundID="ethanol"), Compound(compoundID="water")],
        system=[
            System(
                systemID="etoh_water",
                component=[Component(compoundID="ethanol"), Component(compoundID="water")],
            )
        ],
        derivation=[
            Derivation(
                derivationID="der_vexc",
                operationType=OperationType.OTHER,
                operationName="excess_molar_volume_from_density",
                sourceDimension=["rho"],
                description="V^E computed row-wise from the measured density "
                "and the pure-component molar volumes.",
            )
        ],
        stateSpace=[
            StateSpace(
                stateSpaceID="ss6",
                inputDimension=[
                    Dimension(
                        dimensionID="x_etoh",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="ethanol",
                    )
                ],
                outputDimension=[
                    Dimension(dimensionID="rho", quantity=QuantityKind.DENSITY, unit=_u("kg/m3")),
                    Dimension(
                        dimensionID="vexc",
                        quantity=QuantityKind.EXCESS_MOLAR_VOLUME,
                        unit=_u("cm3/mol"),
                        derivationID="der_vexc",
                        referenceState=ReferenceState(standardState="pure liquids"),
                    ),
                ],
            )
        ],
        dataset=[
            DataSet(
                datasetID="d6",
                systemID="etoh_water",
                stateSpaceID="ss6",
                series=[
                    Series(
                        seriesID="s6a",
                        phase=Phase.LIQUID,
                        condition=[
                            Condition(
                                conditionID="c_t",
                                quantity=QuantityKind.TEMPERATURE,
                                value=298.15,
                                unit=_u("K"),
                            )
                        ],
                        datapoint=[
                            DataPoint(
                                datapointID="s6a_p1",
                                inputValue=[DimensionValue(dimensionID="x_etoh", value=0.5)],
                                outputValue=[
                                    DimensionValue(dimensionID="rho", value=914.5),
                                    DimensionValue(dimensionID="vexc", value=-1.162),
                                ],
                            )
                        ],
                    )
                ],
            )
        ],
    )


def test_s6_constructs():
    doc = _roundtrip(scenario_6())
    assert doc.derivation[0].sourceDimension == ["rho"]
    rho, vexc = doc.stateSpace[0].outputDimension
    assert rho.derivationID is None and vexc.derivationID == "der_vexc"


# ---------------------------------------------------------------------------
# Scenario 7 (D4, D11, D3) — VLE outputs, saturation, no mixed encoding
# ---------------------------------------------------------------------------


def scenario_7() -> FAIRFluidsDocument:
    """T-x-y at fixed p (x, y as phase-tagged OUTPUTS) plus ρ_L along the
    saturation line (constraint form, no fabricated pressure number)."""
    return FAIRFluidsDocument(
        documentID="s7_vle_saturation",
        version="3.3",
        compound=[Compound(compoundID="ethanol"), Compound(compoundID="water")],
        system=[
            System(
                systemID="etoh_water",
                component=[Component(compoundID="ethanol"), Component(compoundID="water")],
            )
        ],
        stateSpace=[
            StateSpace(
                stateSpaceID="ss7_vle",
                inputDimension=[
                    Dimension(dimensionID="t", quantity=QuantityKind.TEMPERATURE, unit=_u("K")),
                    Dimension(
                        dimensionID="z_etoh",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="ethanol",
                    ),
                    # The feed is a coordinate of the state like any other, so
                    # both components get an axis (CMP007): a stated entry
                    # without one would sit outside the signature.
                    Dimension(
                        dimensionID="z_water",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="water",
                    ),
                ],
                outputDimension=[
                    Dimension(
                        dimensionID="x_etoh",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="ethanol",
                        phase=Phase.LIQUID,
                    ),
                    Dimension(
                        dimensionID="y_etoh",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="ethanol",
                        phase=Phase.GAS,
                    ),
                ],
            ),
            StateSpace(
                stateSpaceID="ss7_sat",
                inputDimension=[
                    Dimension(dimensionID="t", quantity=QuantityKind.TEMPERATURE, unit=_u("K"))
                ],
                outputDimension=[
                    Dimension(
                        dimensionID="rho_l",
                        quantity=QuantityKind.DENSITY,
                        unit=_u("kg/m3"),
                        phase=Phase.LIQUID,
                    )
                ],
            ),
        ],
        dataset=[
            DataSet(
                datasetID="d7_vle",
                systemID="etoh_water",
                stateSpaceID="ss7_vle",
                series=[
                    Series(
                        seriesID="s7_vle",
                        condition=[
                            Condition(
                                conditionID="c_p",
                                quantity=QuantityKind.PRESSURE,
                                value=101.325,
                                unit=_u("kPa"),
                            ),
                            Condition(
                                conditionID="c_feed",
                                composition=Composition(
                                    type=CompositionType.MOLE_FRACTION,
                                    entry=[
                                        CompositionEntry(
                                            compoundID="ethanol", value=0.3, dimensionID="z_etoh"
                                        ),
                                        CompositionEntry(
                                            compoundID="water", value=0.7, dimensionID="z_water"
                                        ),
                                    ],
                                ),
                            ),
                        ],
                        datapoint=[
                            DataPoint(
                                datapointID="s7_vle_p1",
                                inputValue=[DimensionValue(dimensionID="t", value=354.85)],
                                outputValue=[
                                    DimensionValue(dimensionID="x_etoh", value=0.300),
                                    DimensionValue(dimensionID="y_etoh", value=0.583),
                                ],
                            )
                        ],
                    )
                ],
            ),
            DataSet(
                datasetID="d7_sat",
                systemID="etoh_water",
                stateSpaceID="ss7_sat",
                series=[
                    Series(
                        seriesID="s7_sat",
                        phase=Phase.LIQUID,
                        condition=[
                            Condition(
                                conditionID="c_psat",
                                quantity=QuantityKind.PRESSURE,
                                constraint=StateConstraint.SATURATION,
                            )
                        ],
                        datapoint=[
                            DataPoint(
                                datapointID="s7_sat_p1",
                                inputValue=[DimensionValue(dimensionID="t", value=350.0)],
                                outputValue=[DimensionValue(dimensionID="rho_l", value=895.1)],
                            )
                        ],
                    )
                ],
            ),
        ],
    )


def scenario_7_mixed() -> FAIRFluidsDocument:
    """NEGATIVE: a phaseGroup member itself carrying values on dimensions
    of more than one phase — the double encoding the D3 rule must reject."""
    doc = scenario_7()
    vle = doc.dataset[0].series[0]
    vle.datapoint[0].phaseGroup = "eq1"  # member of a group …
    # … while already carrying liquid- AND gas-phase dimension values.
    return doc


def test_s7_constructs():
    doc = _roundtrip(scenario_7())
    sat_cond = doc.dataset[1].series[0].condition[0]
    assert sat_cond.constraint is StateConstraint.SATURATION
    assert sat_cond.value is None
    x, y = doc.stateSpace[0].outputDimension
    assert (x.phase, y.phase) == (Phase.LIQUID, Phase.GAS)


# ---------------------------------------------------------------------------
# Scenario 8 (D1) — the input vector assembles by pure ID join
# ---------------------------------------------------------------------------


def scenario_8() -> FAIRFluidsDocument:
    """Fixed-composition T-scan: composition axes declared, bound in the
    condition via entry-level dimensionIDs. No quantity heuristics."""
    return FAIRFluidsDocument(
        documentID="s8_id_join",
        version="3.3",
        compound=[Compound(compoundID="chcl"), Compound(compoundID="glycerol")],
        system=[
            System(
                systemID="glyceline",
                component=[Component(compoundID="chcl"), Component(compoundID="glycerol")],
            )
        ],
        stateSpace=[
            StateSpace(
                stateSpaceID="ss8",
                inputDimension=[
                    Dimension(dimensionID="t", quantity=QuantityKind.TEMPERATURE, unit=_u("K")),
                    Dimension(
                        dimensionID="x_chcl",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="chcl",
                    ),
                    Dimension(
                        dimensionID="x_gly",
                        quantity=QuantityKind.MOLE_FRACTION,
                        unit=_u("1"),
                        appliesTo="glycerol",
                    ),
                ],
                outputDimension=[
                    Dimension(dimensionID="rho", quantity=QuantityKind.DENSITY, unit=_u("kg/m3"))
                ],
            )
        ],
        dataset=[
            DataSet(
                datasetID="d8",
                systemID="glyceline",
                stateSpaceID="ss8",
                series=[
                    Series(
                        seriesID="s8a",
                        phase=Phase.LIQUID,
                        condition=[
                            Condition(
                                conditionID="c_x",
                                composition=Composition(
                                    type=CompositionType.MOLE_FRACTION,
                                    entry=[
                                        CompositionEntry(
                                            compoundID="chcl", value=0.3333, dimensionID="x_chcl"
                                        ),
                                        CompositionEntry(
                                            compoundID="glycerol", value=0.6667, dimensionID="x_gly"
                                        ),
                                    ],
                                ),
                            )
                        ],
                        datapoint=[
                            DataPoint(
                                datapointID=f"s8a_p{i}",
                                inputValue=[DimensionValue(dimensionID="t", value=t)],
                                outputValue=[DimensionValue(dimensionID="rho", value=r)],
                            )
                            for i, (t, r) in enumerate(
                                [(293.15, 1194.6), (313.15, 1183.1), (333.15, 1171.5)], 1
                            )
                        ],
                    )
                ],
            )
        ],
    )


def scenario_8_underdetermined() -> FAIRFluidsDocument:
    """UNDER_DETERMINED variant: only the known entry has an axis."""
    doc = scenario_8()
    doc.documentID = "s8_underdetermined"
    space = doc.stateSpace[0]
    space.inputDimension = [d for d in space.inputDimension if d.dimensionID != "x_gly"]
    comp = doc.dataset[0].series[0].condition[0].composition
    comp.closure = CompositionClosure.UNDER_DETERMINED
    comp.entry = [e for e in comp.entry if e.compoundID == "chcl"]
    return doc


def test_s8_constructs():
    doc = _roundtrip(scenario_8())
    entries = doc.dataset[0].series[0].condition[0].composition.entry
    assert [e.dimensionID for e in entries] == ["x_chcl", "x_gly"]
    under = _roundtrip(scenario_8_underdetermined())
    comp = under.dataset[0].series[0].condition[0].composition
    assert comp.closure is CompositionClosure.UNDER_DETERMINED
    assert len(comp.entry) == 1


# ---------------------------------------------------------------------------
# D12 — analysis-layer additions construct (full scenarios follow in Phase 6)
# ---------------------------------------------------------------------------


def test_analysis_fields_construct():
    fm = FittedModel(
        modelID="vft_glyceline",
        name="vft",
        modelEquation="ln(eta) = ln(A) + B / (T - T0)",
        fittedQuantity=QuantityKind.VISCOSITY,
        variable=[
            ModelVariable(symbol="T", dimensionID="t", role=VariableRole.INPUT),
            ModelVariable(
                symbol="eta",
                quantity=QuantityKind.VISCOSITY,
                unit=_u("mPa.s"),
                role=VariableRole.OUTPUT,
            ),
        ],
        parameter=[
            FittedParameter(name="lnA", value=-3.21),
            FittedParameter(name="B", value=915.0, unit=_u("K")),
            FittedParameter(name="T0", value=172.4, unit=_u("K")),
            FittedParameter(name="offset_s1", value=0.012, appliesToSeries="s5a"),
        ],
    )
    fm2 = FittedModel.model_validate_json(fm.model_dump_json())
    assert fm2.variable[0].dimensionID == "t"
    assert fm2.variable[1].role is VariableRole.OUTPUT
    assert fm2.parameter[3].appliesToSeries == "s5a"


# ---------------------------------------------------------------------------
# Stage 2 — validator (Phase 2)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "builder",
    [
        scenario_1,
        scenario_2,
        scenario_3,
        scenario_4,
        scenario_5,
        scenario_6,
        scenario_7,
        scenario_8,
        scenario_8_underdetermined,
    ],
)
def test_scenarios_validate(builder):
    errs = _errors(builder())
    assert not errs, [f"{i.code}: {i.message}" for i in errs]


def test_s7_mixed_encoding_rejected():
    errs = _errors(scenario_7_mixed())
    assert errs, "a phaseGroup member carrying multi-phase values must be an ERROR"


# ---------------------------------------------------------------------------
# Stage 3 — DataFrame: can a consumer read back what the scenario encoded?
# ---------------------------------------------------------------------------


def test_s8_dataframe_pure_id_join():
    df = to_dataframe(scenario_8().model_dump(mode="json", exclude_none=True))
    assert len(df) == 3
    # the fixed composition sits in the columns the axes name, on every row
    for label, value in (("mole_fraction(chcl)", 0.3333),
                         ("mole_fraction(glycerol)", 0.6667)):
        assert df[label].tolist() == [value] * 3
    # the raw dimensionIDs never become columns
    assert not {"x_chcl", "x_gly"} & set(df.columns)


def test_s3_dataframe_carries_the_molar_basis():
    axes = to_dataframe(
        scenario_3().model_dump(mode="json", exclude_none=True)
    ).attrs["axes"]
    assert axes["excess_molar_volume [cm3/mol]"]["molar_basis"] == "chcl + 2 glycerol"


def test_s4_dataframe_separates_the_two_water_bases():
    df = to_dataframe(scenario_4().model_dump(mode="json", exclude_none=True))
    assert set(df["composition_water_basis"]) == {"nominal", "water_included"}
    # the two series are the same sample; only the basis tells them apart
    assert df["composition_water_basis"].nunique() == 2


def test_s5_dataframe_exposes_the_budget_and_the_relative_u():
    doc = scenario_5().model_dump(mode="json", exclude_none=True)
    budget = uncertainty_budget(doc)
    key = set(zip(budget["dimensionID"], budget["name"], budget["correlation_scope"], strict=True))
    assert ("rho", "composition", "series") in key
    assert ("eta", "composition", "series") in key  # one source, correlated across axes
    assert ("rho", "calibration", "dataset") in key
    long = to_dataframe(doc, format="long")
    eta = long.loc[long["quantity"] == "viscosity"].iloc[0]
    assert eta["uncertainty_relative"] == 0.02           # as reported
    assert eta["uncertainty"] == pytest.approx(5.62)     # 0.02 * 281.0


def test_s6_dataframe_flags_the_derived_column():
    df = to_dataframe(scenario_6().model_dump(mode="json", exclude_none=True))
    axes = df.attrs["axes"]
    assert axes["excess_molar_volume [cm3/mol]"]["derivation"] == "der_vexc"
    assert axes["density [kg/m3]"]["derivation"] is None
    # the points themselves are primary — only the column is derived
    assert not df["derived"].any()


def test_s7_dataframe_keeps_phases_apart_and_names_the_constraint():
    df = to_dataframe(scenario_7().model_dump(mode="json", exclude_none=True))
    assert "mole_fraction(ethanol)@liquid" in df.columns
    assert "mole_fraction(ethanol)@gas" in df.columns
    sat = df.loc[df["state_constraint"].notna(), "state_constraint"].unique()
    assert sat.tolist() == ["pressure=saturation"]
    # the saturation series gets no invented pressure
    assert df.loc[df["state_constraint"].notna(), "pressure [kPa]"].isna().all()


@pytest.mark.parametrize(
    "builder",
    [scenario_1, scenario_2, scenario_3, scenario_4, scenario_5, scenario_6, scenario_7],
)
def test_scenarios_dataframe_smoke(builder):
    df = to_dataframe(builder().model_dump(mode="json", exclude_none=True))
    assert len(df) >= 1

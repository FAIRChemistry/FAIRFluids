from fairfluids_neo4j.identity import fluid_identity_key


def test_fluid_key_is_stable_under_rounding_and_key_order():
    left = fluid_identity_key(
        system_key="sha256:abc",
        fractions={"inchi:WATER": 0.30004, "inchi:GLY": 0.69996},
        phase="liquid",
    )
    right = fluid_identity_key(
        system_key="sha256:abc",
        fractions={"inchi:GLY": 0.7, "inchi:WATER": 0.3},
        phase="Liquid",
    )
    assert left == right


def test_zero_fraction_is_absence():
    with_zero = fluid_identity_key(
        system_key="s",
        fractions={"inchi:A": 1.0, "inchi:B": 0.0},
        phase=None,
    )
    without = fluid_identity_key(
        system_key="s",
        fractions={"inchi:A": 1.0},
        phase=None,
    )
    assert with_zero == without


def test_phase_and_system_split_identity():
    base = dict(system_key="s", fractions={"inchi:A": 1.0})
    assert fluid_identity_key(**base, phase="liquid") != fluid_identity_key(
        **base, phase="vapor"
    )
    assert fluid_identity_key(
        system_key="s1", fractions={"inchi:A": 1.0}
    ) != fluid_identity_key(system_key="s2", fractions={"inchi:A": 1.0})

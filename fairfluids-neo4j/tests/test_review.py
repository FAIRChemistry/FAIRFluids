import pytest
from fairfluids_neo4j.review import ReviewGateError, assert_loadable, review_status_of


def test_missing_curation_is_unreviewed():
    assert review_status_of({"documentID": "x"}) == "unreviewed"
    assert review_status_of({"curation": {}}) == "unreviewed"


def test_gate_blocks_unreviewed_by_default():
    with pytest.raises(ReviewGateError, match="unreviewed"):
        assert_loadable({"documentID": "x", "curation": {"reviewStatus": "unreviewed"}})


def test_gate_allows_auto_validated_and_above():
    for status in ("auto_validated", "human_reviewed", "published"):
        assert (
            assert_loadable({"documentID": "x", "curation": {"reviewStatus": status}})
            == status
        )


def test_include_unreviewed_overrides():
    assert (
        assert_loadable(
            {"documentID": "x"},
            include_unreviewed=True,
        )
        == "unreviewed"
    )


def test_the_batch_cli_can_pass_the_override():
    """The gate's error message tells the caller to pass --include-unreviewed,
    and the ThermoML ingest marks every document unreviewed — so a corpus
    batch is only possible if the flag actually exists."""
    from fairfluids_neo4j.thermoml_batch import _parser

    assert _parser().parse_args(["dir"]).include_unreviewed is False
    assert _parser().parse_args(["dir", "--include-unreviewed"]).include_unreviewed


def test_the_message_names_a_flag_the_cli_has():
    from fairfluids_neo4j.thermoml_batch import _parser

    with pytest.raises(ReviewGateError) as caught:
        assert_loadable({"documentID": "x"})
    flag = "--include-unreviewed"
    assert flag in str(caught.value)
    assert any(flag in (action.option_strings or []) for action in _parser()._actions)

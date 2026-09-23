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

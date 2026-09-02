"""Full API-driven eLabFTW ingest: call sequence + compound find-or-create.

Uses an injected fake HTTP session so the whole flow is exercised offline —
no eLabFTW instance, no network. Asserts the REST contract we depend on:
entity create -> patch -> tags -> uploads -> compound resolve -> link.
"""

import json

import pytest

from fairfluids.export.elabftw_api import (
    ElabClient,
    ElabError,
    import_document,
    resolve_compound,
)

DOC = {
    "documentID": "10.1000/demo",
    "citation": {"doi": "10.1000/demo", "author": [{"givenName": "A", "familyName": "B"}]},
    "curation": {"date": "2026-07-24", "reviewStatus": "unreviewed"},
    "compound": [
        {"compoundID": "urea", "standardInChIKey": "XSQUKJJJFZCRTK-UHFFFAOYSA-N",
         "commonName": "urea", "molecularFormula": "CH4N2O"},
        {"compoundID": "water", "standardInChIKey": "XLYOFNOQVPJJNP-UHFFFAOYSA-N",
         "commonName": "water", "pubChemID": 962},
    ],
    "system": [{"systemID": "s1", "name": "urea + water",
                "component": [{"compoundID": "urea"}, {"compoundID": "water"}]}],
    "stateSpace": [{
        "stateSpaceID": "ss1",
        "inputDimension": [{"dimensionID": "T", "quantity": "temperature", "unit": {"ucumCode": "K"}}],
        "outputDimension": [{"dimensionID": "y", "quantity": "density", "unit": {"ucumCode": "kg/m3"}}],
    }],
    "method": [{"methodID": "m1", "type": "experimental"}],
    "dataset": [
        {"datasetID": "d1", "name": "rho(T) A", "systemID": "s1", "stateSpaceID": "ss1", "methodID": "m1",
         "series": [{"seriesID": "se1", "datapoint": [
             {"datapointID": "p1", "inputValue": [{"dimensionID": "T", "value": 298.15}],
              "outputValue": [{"dimensionID": "y", "value": 997.0}]}]}]},
        {"datasetID": "d2", "name": "rho(T) B", "systemID": "s1", "stateSpaceID": "ss1", "methodID": "m1",
         "series": [{"seriesID": "se2", "datapoint": [
             {"datapointID": "p2", "inputValue": [{"dimensionID": "T", "value": 308.15}],
              "outputValue": [{"dimensionID": "y", "value": 994.0}]}]}]},
    ],
}


class _Resp:
    def __init__(self, status=201, location=None, payload=None):
        self.status_code = status
        self.headers = {"Location": location} if location else {}
        self._payload = payload if payload is not None else []
        self.text = ""

    def json(self):
        return self._payload


class FakeSession:
    """Records requests; hands back canned responses with incrementing ids.

    ``compounds_found`` maps a query fragment (InChIKey) to an existing compound
    id, letting a test simulate an already-populated inventory.
    """

    def __init__(self, compounds_found=None):
        self.headers = {}
        self.verify = True
        self.calls = []
        self.compounds_found = compounds_found or {}
        self._counter = {}

    def _next(self, kind):
        self._counter[kind] = self._counter.get(kind, 0) + 1
        return self._counter[kind]

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        path = url.split("/api/v2/", 1)[-1]

        if method == "GET" and path.startswith("compounds?q="):
            key = path.split("q=", 1)[-1]
            if key in self.compounds_found:
                return _Resp(200, payload=[{"id": self.compounds_found[key], "inchi_key": key}])
            return _Resp(200, payload=[])
        if method == "GET":  # categories listing etc.
            return _Resp(200, payload=[])

        if method == "POST":
            base = path.split("?", 1)[0].rstrip("/")
            kind = base.rsplit("/", 1)[-1] if base else "x"
            return _Resp(201, location=f"https://x/api/v2/{base}/{self._next(kind)}")
        return _Resp(200)  # PATCH/DELETE


def _paths(session, method=None):
    return [u.split("/api/v2/", 1)[-1] for m, u, _ in session.calls
            if method is None or m == method]


def _client(session):
    return ElabClient("https://x", "key", session=session, logger=lambda m: None)


def test_full_ingest_call_sequence():
    fs = FakeSession()
    ids = import_document(DOC, _client(fs), genre="item", plots=False)
    assert len(ids) == 2

    posts = _paths(fs, "POST")
    assert posts.count("items") == 2                    # two entries created
    assert any(p.endswith("/tags") for p in posts)
    assert sum(p.endswith("/uploads") for p in posts) == 2  # fairfluids.json each
    # each entry linked to two compounds
    assert sum("/compounds_links/" in p for p in posts) == 4
    # every entry got one main PATCH carrying title/body/metadata (category is a
    # separate, optional PATCH so it can fail without losing the main fields)
    main_patches = [kw["json"] for m, u, kw in fs.calls
                    if m == "PATCH" and "title" in kw.get("json", {})]
    assert len(main_patches) == 2


def test_patch_carries_native_metadata():
    fs = FakeSession()
    import_document(DOC, _client(fs), genre="item", plots=False, link_compounds=False)
    patch = next(kw["json"] for m, u, kw in fs.calls if m == "PATCH")
    assert patch["title"] == "rho(T) A"
    meta = json.loads(patch["metadata"])
    assert meta["extra_fields"] and meta["elabftw"]["extra_fields_groups"]


def test_compound_matched_by_inchikey_is_reused_not_created():
    # urea already in the inventory -> looked up, never POSTed
    fs = FakeSession(compounds_found={"XSQUKJJJFZCRTK-UHFFFAOYSA-N": 77})
    import_document(DOC, _client(fs), genre="item", plots=False)
    created_compounds = [u for m, u, _ in fs.calls
                         if m == "POST" and u.rstrip("/").endswith("/compounds")]
    # water (not found) is created once; urea (found) is not
    assert len(created_compounds) == 1
    links = [u for m, u, _ in fs.calls if "/compounds_links/77" in u]
    assert len(links) == 2  # existing urea (id 77) linked from both datasets


def test_resolve_compound_dedupes_within_run():
    fs = FakeSession()
    client = _client(fs)
    cache = {}
    a = resolve_compound(client, DOC["compound"][0], cache)
    b = resolve_compound(client, DOC["compound"][0], cache)
    assert a == b
    assert list(cache) == ["XSQUKJJJFZCRTK-UHFFFAOYSA-N"]


def test_resolve_prefers_pubchem_cid_when_not_found():
    fs = FakeSession()
    client = _client(fs)
    resolve_compound(client, DOC["compound"][1], {})  # water has pubChemID 962
    dup = next(kw["json"] for m, u, kw in fs.calls
               if m == "POST" and u.rstrip("/").endswith("/compounds"))
    assert dup == {"action": "duplicate", "cid": 962}


def test_id_from_location_parsing():
    assert ElabClient._id_from_location(_Resp(201, location="https://x/api/v2/items/42")) == 42
    assert ElabClient._id_from_location(_Resp(201, location="https://x/api/v2/compounds/9/")) == 9
    with pytest.raises(ElabError, match="no id in Location header"):
        ElabClient._id_from_location(_Resp(201, location=""))

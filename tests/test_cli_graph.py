from fairfluids.cli import build_parser, main


def test_graph_load_is_on_the_parser():
    args = build_parser().parse_args(
        ["graph", "load", "doc.json", "--include-unreviewed"]
    )
    assert args.command == "graph"
    assert args.document.name == "doc.json"
    assert args.include_unreviewed is True


def test_graph_load_dir_flag():
    args = build_parser().parse_args(["graph", "load", "--dir", "corpus"])
    assert args.directory.name == "corpus"
    assert args.document is None


def test_graph_load_without_adapter_is_a_usage_error(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def _blocked(name, *args, **kwargs):
        if name.startswith("fairfluids_neo4j"):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocked)
    assert main(["graph", "load", "doc.json"]) == 2


def test_a_broken_import_inside_the_adapter_is_not_reported_as_missing(monkeypatch):
    """Any ImportError used to read as "not installed", hiding a real bug."""
    import builtins

    import pytest

    real_import = builtins.__import__

    def _broken(name, *args, **kwargs):
        if name.startswith("fairfluids_neo4j"):
            raise ModuleNotFoundError("No module named 'ucumvert'", name="ucumvert")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _broken)
    with pytest.raises(ModuleNotFoundError, match="ucumvert"):
        main(["graph", "load", "doc.json"])

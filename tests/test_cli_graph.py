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
            raise ImportError("blocked")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocked)
    assert main(["graph", "load", "doc.json"]) == 2

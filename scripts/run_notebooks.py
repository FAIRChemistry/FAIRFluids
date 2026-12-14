#!/usr/bin/env python3
"""Execute the demo notebooks in place, so their stored outputs are real.

A notebook whose outputs were produced by an older schema is worse than one
with no outputs: it *looks* like evidence. After a schema change the ones that
touch the pipeline are therefore re-run, not hand-edited.

    pip install -e ".[all,notebooks]"
    python scripts/run_notebooks.py                 # all of them
    python scripts/run_notebooks.py statespace_pipeline_demo
    python scripts/run_notebooks.py --check         # run, but keep the file

``--check`` is the CI-shaped form: it executes every notebook and fails on the
first error without touching the stored outputs (they are a working-tree
decision, and re-running them produces a large diff by nature).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from fairfluids.console import err, out

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOKS = ROOT / "notebooks"
TIMEOUT_SECONDS = 1800


def run(path: Path, *, write: bool) -> None:
    import nbformat
    from nbclient import NotebookClient

    notebook = nbformat.read(path, as_version=4)
    client = NotebookClient(
        notebook,
        timeout=TIMEOUT_SECONDS,
        kernel_name="python3",
        resources={"metadata": {"path": str(NOTEBOOKS)}},
    )
    client.execute()
    if write:
        nbformat.write(notebook, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "names",
        nargs="*",
        help="notebook stems (default: every .ipynb in notebooks/)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="execute without storing the outputs",
    )
    args = parser.parse_args(argv)

    paths = (
        [NOTEBOOKS / f"{name.removesuffix('.ipynb')}.ipynb" for name in args.names]
        if args.names
        else sorted(NOTEBOOKS.glob("*.ipynb"))
    )
    failures = 0
    for path in paths:
        if not path.exists():
            err.print(f"{path.name}: not found", style="red")
            failures += 1
            continue
        out.print(f"running {path.name} ...", style="dim")
        try:
            run(path, write=not args.check)
        except Exception as exc:  # noqa: BLE001 — the name of the notebook is the point
            err.print(f"{path.name}: FAILED — {type(exc).__name__}: {exc}", style="red")
            failures += 1
            continue
        out.print(f"{path.name}: ok{'' if args.check else ' (outputs stored)'}", style="green")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

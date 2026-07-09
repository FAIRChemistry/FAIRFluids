"""MCP server exposing the FAIRFluids ThermoML pipeline.

Run with ``python -m fairfluids.mcp`` (stdio transport).
"""

from __future__ import annotations

from .server import main, mcp

__all__ = ["main", "mcp"]

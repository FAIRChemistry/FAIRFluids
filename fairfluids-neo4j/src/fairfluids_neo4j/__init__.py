"""FAIRFluids to Neo4j deterministic projection adapter."""

from .canonicalize import (
    CanonicalizationError,
    NonScalarConversionError,
    StateContext,
    canonicalize,
)
from .driver import Neo4jConfig, Neo4jConnection
from .input_adapter import DocumentIR, load_document
from .loader import LoadSummary, Neo4jLoader
from .projection import (
    CompositionNormalizationError,
    GraphProjection,
    ProjectionError,
    make_system_key,
    project_document,
)

__all__ = [
    "CanonicalizationError",
    "CompositionNormalizationError",
    "DocumentIR",
    "GraphProjection",
    "LoadSummary",
    "Neo4jConfig",
    "Neo4jConnection",
    "Neo4jLoader",
    "NonScalarConversionError",
    "ProjectionError",
    "StateContext",
    "canonicalize",
    "load_document",
    "make_system_key",
    "project_document",
]

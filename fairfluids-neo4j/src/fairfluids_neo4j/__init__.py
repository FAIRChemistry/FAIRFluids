"""FAIRFluids to Neo4j deterministic projection adapter."""

from .canonicalize import (
    CanonicalizationError,
    NonScalarConversionError,
    StateContext,
    canonicalize,
)
from .driver import Neo4jConfig, Neo4jConnection
from .identity import fluid_identity_key
from .input_adapter import DocumentIR, load_document
from .loader import DirectoryLoadSummary, LoadSummary, Neo4jLoader
from .projection import (
    CompositionNormalizationError,
    GraphProjection,
    ProjectionError,
    make_system_key,
    project_document,
)
from .query import GraphQuery
from .review import ReviewGateError

__all__ = [
    "CanonicalizationError",
    "CompositionNormalizationError",
    "DirectoryLoadSummary",
    "DocumentIR",
    "GraphProjection",
    "GraphQuery",
    "LoadSummary",
    "Neo4jConfig",
    "Neo4jConnection",
    "Neo4jLoader",
    "NonScalarConversionError",
    "ProjectionError",
    "ReviewGateError",
    "StateContext",
    "canonicalize",
    "fluid_identity_key",
    "load_document",
    "make_system_key",
    "project_document",
]

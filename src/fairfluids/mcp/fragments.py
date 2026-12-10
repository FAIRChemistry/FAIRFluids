"""Typed pieces of a document under construction, each tied to the source.

A document is assembled from small, independently reviewable fragments rather
than produced in one pass. Two properties make that safe:

* every fragment is **typed**, so a malformed submission fails at the tool
  boundary instead of quietly landing in a document;
* every fragment carries a **verbatim quote** from the parsed paper, which the
  server checks (see :mod:`.anchors`). A fact that cannot be pointed at in the
  source is not recorded.

Nothing here holds measurement values: those come from mapped tables, where the
numbers are copied by code. Fragments carry the surrounding facts — who
published it, what the compounds were, how the sample was prepared.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

FragmentKind = Literal[
    "citation",
    "compound",
    "method",
    "preparation",
    "purity",
    "storage",
    "system",
    "external_reference",
]


class Anchor(BaseModel):
    """Where in the source a fragment comes from."""

    model_config = ConfigDict(extra="forbid")

    quote: str = Field(
        description="Verbatim text from the parsed document supporting this fragment. "
        "Copy it exactly — do not paraphrase, translate or reconstruct."
    )
    source: Optional[str] = Field(
        default=None,
        description="Which parsed file the quote was found in ('paper', 'si', …). "
        "Filled by the server from where the match actually occurred, so it "
        "records the fact rather than the submitter's belief.",
    )
    page: Optional[int] = Field(default=None, description="1-based page number, if known.")
    section: Optional[str] = Field(
        default=None, description="Section heading the quote sits under, if known."
    )


# ---------------------------------------------------------------------------
# Payloads — deliberately narrow subsets of the schema classes
# ---------------------------------------------------------------------------


class CitationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doi: Optional[str] = None
    title: Optional[str] = None
    publicationYear: Optional[str] = None
    pubName: Optional[str] = None
    volume: Optional[str] = None
    page: Optional[str] = None
    authors: list[str] = Field(
        default_factory=list, description="Author names as printed, 'Given Family'."
    )


class CompoundPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    compoundID: str = Field(description="Lowercase identifier, e.g. 'chcl', 'glycerol'.")
    commonName: Optional[str] = None
    iupacName: Optional[str] = None
    casNumber: Optional[str] = None
    standardInChI: Optional[str] = None
    standardInChIKey: Optional[str] = None
    smiles: Optional[str] = None
    molecularFormula: Optional[str] = None
    molecularWeight: Optional[float] = None
    pubChemID: Optional[int] = Field(
        default=None,
        description="Where the identifiers above came from. Set it when they were "
        "resolved with `resolve_compound`, not when they were read off the page.",
    )


class MethodPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = "experimental"
    name: Optional[str] = Field(default=None, description="Instrument or technique.")
    description: Optional[str] = None
    software: Optional[str] = None


class PreparationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: Optional[str] = None
    description: Optional[str] = None
    atmosphere: Optional[str] = None
    dryingProcedure: Optional[str] = None
    waterContent: Optional[float] = None
    waterContentUnit: Optional[str] = None
    purityControl: Optional[str] = None


class PurityPayload(BaseModel):
    """Purity of one source chemical, as stated in the Materials section."""

    model_config = ConfigDict(extra="forbid")

    compoundID: str
    value: Optional[float] = Field(default=None, description="Purity in percent, in (0, 100].")
    basis: Optional[str] = Field(default=None, description="mole_fraction | mass_fraction | …")
    analysisMethod: Optional[str] = None
    purificationMethod: Optional[str] = None
    supplier: Optional[str] = None
    waterContent: Optional[float] = None
    waterContentUnit: Optional[str] = None
    source: Optional[str] = Field(
        default=None,
        description="commercial | synthesized_by_authors | synthesized_by_others | "
        "reference_material | natural_product | not_stated.",
    )
    productNumber: Optional[str] = Field(default=None, description="Catalogue number, as printed.")
    lotNumber: Optional[str] = Field(default=None, description="Lot or batch number, as printed.")


class StoragePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    container: Optional[str] = None
    atmosphere: Optional[str] = None
    temperature: Optional[float] = None
    temperatureUnit: Optional[str] = None
    lightExposure: Optional[str] = None
    stabilityObservation: Optional[str] = None
    duration: Optional[float] = Field(
        default=None, description="Time between preparation and measurement."
    )
    durationUnit: Optional[str] = Field(default=None, description="UCUM, e.g. 'h', 'd'.")
    waterContent: Optional[float] = Field(
        default=None, description="Water content measured just before the measurement."
    )
    waterContentUnit: Optional[str] = Field(default=None, description="UCUM, e.g. '%', '[ppm]'.")


class SystemPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = None
    description: Optional[str] = None


class ExternalReferencePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    identifier: str
    description: Optional[str] = None


PAYLOADS: dict[str, type[BaseModel]] = {
    "citation": CitationPayload,
    "compound": CompoundPayload,
    "method": MethodPayload,
    "preparation": PreparationPayload,
    "purity": PurityPayload,
    "storage": StoragePayload,
    "system": SystemPayload,
    "external_reference": ExternalReferencePayload,
}

Payload = Union[
    CitationPayload,
    CompoundPayload,
    MethodPayload,
    PreparationPayload,
    PurityPayload,
    StoragePayload,
    SystemPayload,
    ExternalReferencePayload,
]


class Fragment(BaseModel):
    """One extracted fact, its source anchor, and its review state."""

    model_config = ConfigDict(extra="forbid")

    fragmentID: str
    kind: FragmentKind
    payload: dict[str, Any]
    anchor: Anchor
    #: Filled by the server when the fragment is accepted — never by the caller.
    anchor_check: Optional[dict[str, Any]] = None
    extractor: Optional[str] = Field(
        default=None, description="Model or tool that produced this fragment."
    )
    confidence: Optional[float] = Field(
        default=None, description="Extractor's own confidence in (0, 1], for triage."
    )
    review: Literal["unreviewed", "verified", "rejected"] = "unreviewed"
    review_note: Optional[str] = None
    created: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def typed_payload(self) -> BaseModel:
        """Validate the payload against its kind's model."""
        return PAYLOADS[self.kind].model_validate(self.payload)


class FragmentError(ValueError):
    """A fragment cannot be accepted."""


def validate_payload(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Type-check *payload* for *kind*, returning it normalised.

    Raises with the field names, so a malformed submission is corrected rather
    than silently dropped.
    """
    if kind not in PAYLOADS:
        raise FragmentError(f"unknown fragment kind {kind!r}; expected one of {sorted(PAYLOADS)}")
    try:
        model = PAYLOADS[kind].model_validate(payload)
    except Exception as exc:
        raise FragmentError(f"invalid {kind} payload: {exc}") from exc
    return model.model_dump(exclude_none=True)

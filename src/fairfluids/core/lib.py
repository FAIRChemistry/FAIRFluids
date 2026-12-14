"""
This file contains Pydantic model definitions for data validation.

Pydantic is a data validation library that uses Python type annotations.
It allows you to define data models with type hints that are validated
at runtime while providing static type checking.

Usage example:
```python
from my_model import MyModel

# Validates data at runtime
my_model = MyModel(name="John", age=30)

# Type-safe - my_model has correct type hints
print(my_model.name)

# Will raise error if validation fails
try:
    MyModel(name="", age=30)
except ValidationError as e:
    print(e)
```

For more information see:
https://docs.pydantic.dev/

WARNING: This is an auto-generated file.
Do not edit directly - any changes will be overwritten.
"""


## This is a generated file. Do not modify it manually!

from __future__ import annotations
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, Generic, TypeVar, Union
from enum import Enum
from uuid import uuid4
from datetime import date, datetime

# Filter Wrapper definition used to filter a list of objects
# based on their attributes
Cls = TypeVar("Cls")

class FilterWrapper(Generic[Cls]):
    """Wrapper class to filter a list of objects based on their attributes"""

    def __init__(self, collection: list[Cls], **kwargs):
        self.collection = collection
        self.kwargs = kwargs

    def filter(self) -> list[Cls]:
        for key, value in self.kwargs.items():
            self.collection = [
                item for item in self.collection if self._fetch_attr(key, item) == value
            ]
        return self.collection

    def _fetch_attr(self, name: str, item: Cls):
        try:
            return getattr(item, name)
        except AttributeError:
            raise AttributeError(f"{item} does not have attribute {name}")


# JSON-LD Helper Functions
def add_namespace(obj, prefix: str | None, iri: str | None):
    """Adds a namespace to the JSON-LD context

    Args:
        prefix (str): The prefix to add
        iri (str): The IRI to add
    """
    if prefix is None and iri is None:
        return
    elif prefix and iri is None:
        raise ValueError("If prefix is provided, iri must also be provided")
    elif iri and prefix is None:
        raise ValueError("If iri is provided, prefix must also be provided")

    obj.ld_context[prefix] = iri # type: ignore

def validate_prefix(term: str | dict, prefix: str):
    """Validates that a term is prefixed with a given prefix

    Args:
        term (str): The term to validate
        prefix (str): The prefix to validate against

    Returns:
        bool: True if the term is prefixed with the prefix, False otherwise
    """

    if isinstance(term, dict) and not term["@id"].startswith(prefix + ":"):
        raise ValueError(f"Term {term} is not prefixed with {prefix}")
    elif isinstance(term, str) and not term.startswith(prefix + ":"):
        raise ValueError(f"Term {term} is not prefixed with {prefix}")

# Model Definitions

class FAIRFluidsDocument(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    documentID: Optional[str] = Field(
        default=None,
        description="""Globally unique identifier for this document (e.g.
        a DOI-derived slug or UUID). Namespaces
        all local identifiers when multiple
        documents are merged into one store or
        knowledge graph.""",
    )
    version: Optional[str] = Field(
        default=None,
        description="""Schema version this document conforms to, as a
        semantic version string (e.g. '1.0').
        Which software wrote the document
        is recorded in Curation.tool and
        Curation.toolVersion.""",
    )
    citation: Optional[Citation] = Field(
        default=None,
        description="""Default bibliographic source for the whole
        document. Individual datasets may override
        it.""",
    )
    curation: Optional[Curation] = Field(
        default=None,
        description="""Default data-provenance / curation context for
        the whole document (who produced this
        record, how, with which tool, review
        status). Individual datasets may override
        it. Distinct from (the scientific source)
        and from (how the data themselves were
        measured): this describes how the record
        came to exist.""",
    )
    compound: list[Compound] = Field(
        default_factory=list,
        description="""Every chemical entity referenced anywhere in the
        document. Compounds are defined once here
        and referenced by ID.""",
    )
    system: list[System] = Field(
        default_factory=list,
        description="""Every chemical system (compositional identity)
        referenced in the document. Systems are
        defined once here and referenced by ID.""",
    )
    sample: list[Sample] = Field(
        default_factory=list,
        description="""Every physical sample (prepared batch) measured
        in the document. Samples are defined once
        here and referenced by , so that several
        series — also in different datasets — can
        state that they measured the same physical
        sample.""",
    )
    stateSpace: list[StateSpace] = Field(
        default_factory=list,
        description="""Reusable state-space definitions. A dataset
        references one of these by ID rather than
        declaring it inline, so that datasets
        sharing an identical function signature
        share one definition.""",
    )
    method: list[Method] = Field(
        default_factory=list,
        description="""Every method referenced in the document. Methods
        are defined once here and referenced
        by methodID, mirroring the define-once
        pattern of compounds, systems, and state
        spaces.""",
    )
    derivation: list[Derivation] = Field(
        default_factory=list,
        description="""Every derivation referenced in the document,
        defined once and referenced by
        derivationID from dimensions, data points,
        or single values. A derivation shared by a
        whole derived column is thus written once,
        not per row.""",
    )
    dataset: list[DataSet] = Field(
        default_factory=list,
        description="""The measured data, grouped into datasets.""",
    )
    externalReference: list[ExternalReference] = Field(
        default_factory=list,
        description="""Document-level links to records in other data
        models.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:FAIRFluidsDocument/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:FAIRFluidsDocument",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "documentID": {
                "@type": "@id",
            },
        }
    )

    def filter_compound(self, **kwargs) -> list[Compound]:
        """Filters the compound attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Compound]: The filtered list of Compound objects
        """

        return FilterWrapper[Compound](self.compound, **kwargs).filter()

    def filter_system(self, **kwargs) -> list[System]:
        """Filters the system attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[System]: The filtered list of System objects
        """

        return FilterWrapper[System](self.system, **kwargs).filter()

    def filter_sample(self, **kwargs) -> list[Sample]:
        """Filters the sample attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Sample]: The filtered list of Sample objects
        """

        return FilterWrapper[Sample](self.sample, **kwargs).filter()

    def filter_stateSpace(self, **kwargs) -> list[StateSpace]:
        """Filters the stateSpace attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[StateSpace]: The filtered list of StateSpace objects
        """

        return FilterWrapper[StateSpace](self.stateSpace, **kwargs).filter()

    def filter_method(self, **kwargs) -> list[Method]:
        """Filters the method attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Method]: The filtered list of Method objects
        """

        return FilterWrapper[Method](self.method, **kwargs).filter()

    def filter_derivation(self, **kwargs) -> list[Derivation]:
        """Filters the derivation attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Derivation]: The filtered list of Derivation objects
        """

        return FilterWrapper[Derivation](self.derivation, **kwargs).filter()

    def filter_dataset(self, **kwargs) -> list[DataSet]:
        """Filters the dataset attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[DataSet]: The filtered list of DataSet objects
        """

        return FilterWrapper[DataSet](self.dataset, **kwargs).filter()

    def filter_externalReference(self, **kwargs) -> list[ExternalReference]:
        """Filters the externalReference attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ExternalReference]: The filtered list of ExternalReference objects
        """

        return FilterWrapper[ExternalReference](self.externalReference, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_compound(
        self,
        compoundID: str,
        standardInChIKey: Optional[str]= None,
        standardInChI: Optional[str]= None,
        smiles: Optional[str]= None,
        selfies: Optional[str]= None,
        iupacName: Optional[str]= None,
        commonName: Optional[str]= None,
        pubChemID: Optional[int]= None,
        casNumber: Optional[str]= None,
        molecularFormula: Optional[str]= None,
        molecularWeight: Optional[float]= None,
        charge: Optional[int]= None,
        tag: list[str]= [],
        lot: list[ChemicalLot]= [],
        **kwargs,
    ):
        params = {
            "compoundID": compoundID,
            "standardInChIKey": standardInChIKey,
            "standardInChI": standardInChI,
            "smiles": smiles,
            "selfies": selfies,
            "iupacName": iupacName,
            "commonName": commonName,
            "pubChemID": pubChemID,
            "casNumber": casNumber,
            "molecularFormula": molecularFormula,
            "molecularWeight": molecularWeight,
            "charge": charge,
            "tag": tag,
            "lot": lot
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.compound.append(
            Compound(**params)
        )

        return self.compound[-1]


    def add_to_system(
        self,
        systemID: str,
        name: Optional[str]= None,
        description: Optional[str]= None,
        component: list[Component]= [],
        **kwargs,
    ):
        params = {
            "systemID": systemID,
            "name": name,
            "description": description,
            "component": component
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.system.append(
            System(**params)
        )

        return self.system[-1]


    def add_to_sample(
        self,
        sampleID: str,
        description: Optional[str]= None,
        preparedAt: Optional[str]= None,
        derivedFrom: Optional[str]= None,
        reuseCycle: Optional[int]= None,
        recoveryMethod: Optional[str]= None,
        recoveredFraction: Optional[float]= None,
        preparation: Optional[Preparation]= None,
        externalReference: list[ExternalReference]= [],
        **kwargs,
    ):
        params = {
            "sampleID": sampleID,
            "description": description,
            "preparedAt": preparedAt,
            "derivedFrom": derivedFrom,
            "reuseCycle": reuseCycle,
            "recoveryMethod": recoveryMethod,
            "recoveredFraction": recoveredFraction,
            "preparation": preparation,
            "externalReference": externalReference
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.sample.append(
            Sample(**params)
        )

        return self.sample[-1]


    def add_to_stateSpace(
        self,
        stateSpaceID: str,
        name: Optional[str]= None,
        inputParameter: list[Dimension]= [],
        outputProperty: list[Dimension]= [],
        **kwargs,
    ):
        params = {
            "stateSpaceID": stateSpaceID,
            "name": name,
            "inputParameter": inputParameter,
            "outputProperty": outputProperty
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.stateSpace.append(
            StateSpace(**params)
        )

        return self.stateSpace[-1]


    def add_to_method(
        self,
        methodID: str,
        type: Optional[MethodType]= None,
        name: Optional[str]= None,
        description: Optional[str]= None,
        software: Optional[str]= None,
        parameter: list[KeyValue]= [],
        **kwargs,
    ):
        params = {
            "methodID": methodID,
            "type": type,
            "name": name,
            "description": description,
            "software": software,
            "parameter": parameter
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.method.append(
            Method(**params)
        )

        return self.method[-1]


    def add_to_derivation(
        self,
        derivationID: str,
        operationType: OperationType,
        operationName: Optional[str]= None,
        sourceDatapoint: list[str]= [],
        sourceSeries: list[str]= [],
        sourceFittedModel: list[str]= [],
        sourceDimension: list[str]= [],
        externalSource: list[ExternalReference]= [],
        parameter: list[KeyValue]= [],
        qualityMetric: list[KeyValue]= [],
        software: Optional[str]= None,
        softwareVersion: Optional[str]= None,
        description: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "derivationID": derivationID,
            "operationType": operationType,
            "operationName": operationName,
            "sourceDatapoint": sourceDatapoint,
            "sourceSeries": sourceSeries,
            "sourceFittedModel": sourceFittedModel,
            "sourceDimension": sourceDimension,
            "externalSource": externalSource,
            "parameter": parameter,
            "qualityMetric": qualityMetric,
            "software": software,
            "softwareVersion": softwareVersion,
            "description": description
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.derivation.append(
            Derivation(**params)
        )

        return self.derivation[-1]


    def add_to_dataset(
        self,
        datasetID: str,
        systemID: str,
        stateSpaceID: str,
        name: Optional[str]= None,
        description: Optional[str]= None,
        methodID: Optional[str]= None,
        citation: Optional[Citation]= None,
        series: list[Series]= [],
        fittedModel: list[FittedModel]= [],
        curation: Optional[Curation]= None,
        externalReference: list[ExternalReference]= [],
        **kwargs,
    ):
        params = {
            "datasetID": datasetID,
            "systemID": systemID,
            "stateSpaceID": stateSpaceID,
            "name": name,
            "description": description,
            "methodID": methodID,
            "citation": citation,
            "series": series,
            "fittedModel": fittedModel,
            "curation": curation,
            "externalReference": externalReference
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.dataset.append(
            DataSet(**params)
        )

        return self.dataset[-1]


    def add_to_externalReference(
        self,
        referenceID: Optional[str]= None,
        type: Optional[ReferenceType]= None,
        identifier: Optional[str]= None,
        description: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "referenceID": referenceID,
            "type": type,
            "identifier": identifier,
            "description": description
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.externalReference.append(
            ExternalReference(**params)
        )

        return self.externalReference[-1]

class Citation(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    doi: Optional[str] = Field(
        default=None,
        description="""Digital Object Identifier. The preferred
        persistent identifier; provide it whenever
        one exists.""",
    )
    litType: Optional[LitType] = Field(
        default=None,
        description="""Type of source document.""",
    )
    title: Optional[str] = Field(
        default=None,
        description="""Title of the cited work.""",
    )
    author: list[Author] = Field(
        default_factory=list,
        description="""Ordered list of authors.""",
    )
    publicationYear: Optional[str] = Field(
        default=None,
        description="""Year of publication (ISO 8601 year, e.g. '2024').""",
    )
    pubName: Optional[str] = Field(
        default=None,
        description="""Name of the journal, book, or conference.""",
    )
    volume: Optional[str] = Field(
        default=None,
        description="""Volume identifier, if applicable.""",
    )
    page: Optional[str] = Field(
        default=None,
        description="""Page range, e.g. '123-135'.""",
    )
    url: Optional[str] = Field(
        default=None,
        description="""Direct URL to the publication landing page.""",
    )
    identifier: list[KeyValue] = Field(
        default_factory=list,
        description="""Additional source identifiers without a dedicated
        field (e.g. TRCRefID, CODEN, ISSN,
        ISBN, patent number). Preserves ThermoML
        bibliographic detail without widening
        the core.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Citation/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Citation",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "doi": "schema:identifier",
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "title": "schema:name",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )

    def filter_author(self, **kwargs) -> list[Author]:
        """Filters the author attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Author]: The filtered list of Author objects
        """

        return FilterWrapper[Author](self.author, **kwargs).filter()

    def filter_identifier(self, **kwargs) -> list[KeyValue]:
        """Filters the identifier attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[KeyValue]: The filtered list of KeyValue objects
        """

        return FilterWrapper[KeyValue](self.identifier, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_author(
        self,
        givenName: Optional[str]= None,
        familyName: Optional[str]= None,
        orcid: Optional[str]= None,
        email: Optional[str]= None,
        affiliation: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "givenName": givenName,
            "familyName": familyName,
            "orcid": orcid,
            "email": email,
            "affiliation": affiliation
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.author.append(
            Author(**params)
        )

        return self.author[-1]


    def add_to_identifier(
        self,
        name: Optional[str]= None,
        value: Optional[str]= None,
        numericValue: Optional[float]= None,
        unit: Optional[UnitDefinition]= None,
        **kwargs,
    ):
        params = {
            "name": name,
            "value": value,
            "numericValue": numericValue,
            "unit": unit
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.identifier.append(
            KeyValue(**params)
        )

        return self.identifier[-1]

class Author(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    givenName: Optional[str] = Field(
        default=None,
        description="""Given (first) name.""",
    )
    familyName: Optional[str] = Field(
        default=None,
        description="""Family (last) name.""",
    )
    orcid: Optional[str] = Field(
        default=None,
        description="""ORCID iD in the canonical form '0000-0000-0000-
        0000'.""",
    )
    email: Optional[str] = Field(
        default=None,
        description="""Contact email.""",
    )
    affiliation: Optional[str] = Field(
        default=None,
        description="""Institutional affiliation at time of publication.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Author/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Author",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "email": "schema:email",
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "familyName": "schema:familyName",
            "givenName": "schema:givenName",
            "orcid": "schema:identifier",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class Compound(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    compoundID: str = Field(
        default=...,
        description="""Document-unique identifier. Stable, human-readable
        recommended (e.g. 'water', 'chcl'). MUST
        be unique among all compounds in the
        document.""",
    )
    standardInChIKey: Optional[str] = Field(
        default=None,
        description="""The InChIKey — the canonical identity anchor for
        this compound. Two compounds with the same
        InChIKey are the same substance. Strongly
        recommended as the primary chemical
        identity.""",
    )
    standardInChI: Optional[str] = Field(
        default=None,
        description="""Full standard InChI string.""",
    )
    smiles: Optional[str] = Field(
        default=None,
        description="""Canonical SMILES.""",
    )
    selfies: Optional[str] = Field(
        default=None,
        description="""SELFIES encoding. Recommended for ML pipelines.""",
    )
    iupacName: Optional[str] = Field(
        default=None,
        description="""Standardized IUPAC name.""",
    )
    commonName: Optional[str] = Field(
        default=None,
        description="""Short human-readable name.""",
    )
    pubChemID: Optional[int] = Field(
        default=None,
        description="""PubChem CID for external cross-reference.""",
    )
    casNumber: Optional[str] = Field(
        default=None,
        description="""CAS Registry Number (e.g. '67-48-1'). Strongly
        recommended: ThermoML/TRC records are
        keyed by CAS RegNum, so this field makes
        ThermoML ingest lossless and offline.""",
    )
    molecularFormula: Optional[str] = Field(
        default=None,
        description="""Molecular formula in Hill notation (e.g.
        'C5H14ClNO').""",
    )
    molecularWeight: Optional[float] = Field(
        default=None,
        description="""Molar mass in g/mol. Enables mass↔mole conversion
        and ML feature extraction.""",
    )
    charge: Optional[int] = Field(
        default=None,
        description="""Net molecular charge. Defaults to 0. Required
        for ions.""",
    )
    tag: list[str] = Field(
        default_factory=list,
        description="""Free-form descriptors, not interpreted by the
        schema. Useful for grouping and ML
        features (e.g. 'hbd', 'hba', 'ionic',
        'protic'). Vocabulary agreed per project.""",
    )
    lot: list[ChemicalLot] = Field(
        default_factory=list,
        description="""The physical lots of this compound used as source
        chemicals in the document (ThermoML:
        Compound/Sample), each with its origin and
        purification history. Referenced by .""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Compound/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Compound",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "compoundID": {
                "@type": "@id",
            },
        }
    )

    def filter_lot(self, **kwargs) -> list[ChemicalLot]:
        """Filters the lot attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ChemicalLot]: The filtered list of ChemicalLot objects
        """

        return FilterWrapper[ChemicalLot](self.lot, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_lot(
        self,
        lotID: str,
        source: Optional[LotSource]= None,
        supplier: Optional[str]= None,
        productNumber: Optional[str]= None,
        lotNumber: Optional[str]= None,
        status: Optional[LotStatus]= None,
        step: list[PurificationStep]= [],
        externalReference: list[ExternalReference]= [],
        **kwargs,
    ):
        params = {
            "lotID": lotID,
            "source": source,
            "supplier": supplier,
            "productNumber": productNumber,
            "lotNumber": lotNumber,
            "status": status,
            "step": step,
            "externalReference": externalReference
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.lot.append(
            ChemicalLot(**params)
        )

        return self.lot[-1]

class System(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    systemID: str = Field(
        default=...,
        description="""Document-unique identifier. MUST be unique among
        all systems in the document.""",
    )
    name: Optional[str] = Field(
        default=None,
        description="""Optional human-readable name (e.g. 'Glyceline',
        'ChCl/water'). For browsing and display;
        carries no semantics.""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Optional free-text description of the system.""",
    )
    component: list[Component] = Field(
        default_factory=list,
        description="""One entry per compound that participates in this
        system. A pure substance has exactly one
        component; a mixture has two or more.
        A compound appears at most once in a
        system's component list.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:System/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:System",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "systemID": {
                "@type": "@id",
            },
        }
    )

    def filter_component(self, **kwargs) -> list[Component]:
        """Filters the component attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Component]: The filtered list of Component objects
        """

        return FilterWrapper[Component](self.component, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_component(
        self,
        compoundID: str,
        role: Optional[ComponentRole]= None,
        **kwargs,
    ):
        params = {
            "compoundID": compoundID,
            "role": role
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.component.append(
            Component(**params)
        )

        return self.component[-1]

class Component(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    compoundID: str = Field(
        default=...,
        description="""References Compound.compoundID. MUST resolve to a
        compound defined in the document.""",
    )
    role: Optional[ComponentRole] = Field(
        default=None,
        description="""Optional, nominal/advisory only . A human
        orientation hint, never consumed by
        analysis: roles are composition-dependent
        (in a DES/water mixture, water is a minor
        cosolvent at low water content and the
        dominant solvent at high water content)
        and often undefined for n-ary fluids. The
        dominant component is derivable from the
        composition when needed. Domain-specific
        semantics (substrate, catalyst, drug, …)
        belong in linked external documents, not
        here.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Component/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Component",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "compoundID": {
                "@type": "@id",
            },
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class StateSpace(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    stateSpaceID: str = Field(
        default=...,
        description="""Document-unique identifier. MUST be unique among
        all state spaces in the document.""",
    )
    name: Optional[str] = Field(
        default=None,
        description="""Optional human-readable name (e.g. 'T-scan ->
        density, viscosity').""",
    )
    inputParameter: list[Dimension] = Field(
        default_factory=list,
        description="""The independent axes — the n in R^n. At least
        one input dimension is required. Array
        position carries NO meaning; the canonical
        input-vector ordering for ML is given by
        each Dimension's (or, if unset, by sorting
        on ).""",
    )
    outputProperty: list[Dimension] = Field(
        default_factory=list,
        description="""The observed properties — the m in R^m. At least
        one output dimension is required. As for
        inputs, ordering is carried by , not by
        array position.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:StateSpace/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:StateSpace",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "stateSpaceID": {
                "@type": "@id",
            },
        }
    )

    def filter_inputParameter(self, **kwargs) -> list[Dimension]:
        """Filters the inputParameter attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Dimension]: The filtered list of Dimension objects
        """

        return FilterWrapper[Dimension](self.inputParameter, **kwargs).filter()

    def filter_outputProperty(self, **kwargs) -> list[Dimension]:
        """Filters the outputProperty attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Dimension]: The filtered list of Dimension objects
        """

        return FilterWrapper[Dimension](self.outputProperty, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_inputParameter(
        self,
        dimensionID: str,
        quantity: QuantityKind,
        unit: UnitDefinition,
        axisIndex: Optional[int]= None,
        appliesTo: Optional[str]= None,
        phase: Optional[Phase]= None,
        phaseOf: Optional[str]= None,
        referenceState: Optional[ReferenceState]= None,
        domain: Optional[Domain]= None,
        methodID: Optional[str]= None,
        molarBasis: Optional[MolarBasis]= None,
        uncertaintyComponent: list[UncertaintyComponent]= [],
        derivationID: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "dimensionID": dimensionID,
            "quantity": quantity,
            "unit": unit,
            "axisIndex": axisIndex,
            "appliesTo": appliesTo,
            "phase": phase,
            "phaseOf": phaseOf,
            "referenceState": referenceState,
            "domain": domain,
            "methodID": methodID,
            "molarBasis": molarBasis,
            "uncertaintyComponent": uncertaintyComponent,
            "derivationID": derivationID
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.inputParameter.append(
            Dimension(**params)
        )

        return self.inputParameter[-1]


    def add_to_outputProperty(
        self,
        dimensionID: str,
        quantity: QuantityKind,
        unit: UnitDefinition,
        axisIndex: Optional[int]= None,
        appliesTo: Optional[str]= None,
        phase: Optional[Phase]= None,
        phaseOf: Optional[str]= None,
        referenceState: Optional[ReferenceState]= None,
        domain: Optional[Domain]= None,
        methodID: Optional[str]= None,
        molarBasis: Optional[MolarBasis]= None,
        uncertaintyComponent: list[UncertaintyComponent]= [],
        derivationID: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "dimensionID": dimensionID,
            "quantity": quantity,
            "unit": unit,
            "axisIndex": axisIndex,
            "appliesTo": appliesTo,
            "phase": phase,
            "phaseOf": phaseOf,
            "referenceState": referenceState,
            "domain": domain,
            "methodID": methodID,
            "molarBasis": molarBasis,
            "uncertaintyComponent": uncertaintyComponent,
            "derivationID": derivationID
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.outputProperty.append(
            Dimension(**params)
        )

        return self.outputProperty[-1]

class Dimension(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    dimensionID: str = Field(
        default=...,
        description="""Identifier unique within its StateSpace. Used to
        bind values in DataPoints to this axis.""",
    )
    quantity: QuantityKind = Field(
        default=...,
        description="""The physical quantity this axis represents.""",
    )
    unit: UnitDefinition = Field(
        default=...,
        description="""The unit of values along this axis.""",
    )
    axisIndex: Optional[int] = Field(
        default=None,
        description="""Optional explicit ordinal for canonical vector
        assembly (0-based). Within a StateSpace,
        input dimensions and output dimensions
        are indexed independently; where present,
        indices MUST be unique and contiguous
        within their group. When omitted for all
        dimensions of a group, consumers order
        that group by . Replaces reliance on array
        position.""",
    )
    appliesTo: Optional[str] = Field(
        default=None,
        description="""For component-specific quantities (mole fraction,
        mass fraction, partial pressure,
        activity coefficient, …), references the
        Compound the axis describes. REQUIRED
        for such quantities — on input AND output
        dimensions alike — and forbidden otherwise
        (see the QuantityKind section).""",
    )
    phase: Optional[Phase] = Field(
        default=None,
        description="""For phase-resolved data (VLE / LLE / SLE), the
        phase in which this quantity is measured.
        Two dimensions may share the same quantity
        and appliesTo but differ in phase (e.g.
        liquid-phase vs vapor-phase mole fraction
        of the same compound). Omit for single-
        phase data.""",
    )
    phaseOf: Optional[str] = Field(
        default=None,
        description="""Optional. For phases that consist of (or are
        dominated by) one compound — e.g. the
        crystal of a specific component in
        SLE — references that Compound. Only
        valid together with . Maps ThermoML
        PhaseID.nCompIndex.""",
    )
    referenceState: Optional[ReferenceState] = Field(
        default=None,
        description="""Optional. For properties reported relative to
        a reference or standard state (excess,
        relative, and apparent quantities).
        REQUIRED for quantities whose value is
        undefined without it.""",
    )
    domain: Optional[Domain] = Field(
        default=None,
        description="""Optional declared validity range. Advisory only
        — points outside it produce warnings, not
        errors. Mainly useful for correlation/
        model datasets.""",
    )
    methodID: Optional[str] = Field(
        default=None,
        description="""Optional per-axis override of the dataset's
        default Method (e.g. densimetry for
        the density axis and rheometry for the
        viscosity axis of the same dataset). This
        is the only override level: effective
        method = Dimension.methodID if set, else
        DataSet.methodID. A series that used a
        genuinely different instrument is modelled
        as its own DataSet.""",
    )
    molarBasis: Optional[MolarBasis] = Field(
        default=None,
        description="""Optional. For molar and excess quantities whose
        mole refers to a formula unit other than
        the true compounds (pseudo-binary DES
        work: ChCl + 2 glycerol counted as one
        mole of DES). Absent means per mole of
        true compounds. For excess quantities the
        ideal reference combines this basis with .""",
    )
    uncertaintyComponent: list[UncertaintyComponent] = Field(
        default_factory=list,
        description="""Optional uncertainty budget of this axis:
        systematic and random components with an
        explicit correlation scope, declared once
        per axis instead of per value. Per-value
        remains the combined marginal. Components
        with the same (name, correlationScope)
        on different dimensions of one dataset
        describe the SAME error source and are
        fully correlated across those axes.""",
    )
    derivationID: Optional[str] = Field(
        default=None,
        description="""Optional. References a document-level
        Derivation when every value along this
        axis is derived rather than measured
        (e.g. an excess volume computed row-
        wise from the measured density — see
        Derivation.sourceDimension). Per-point
        and per-value overrides exist on DataPoint
        and DimensionValue; the most specific
        reference wins.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Dimension/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Dimension",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "dimensionID": {
                "@type": "@id",
            },
            "quantity": "qudt:hasQuantityKind",
            "appliesTo": {
                "@type": "@id",
            },
            "phaseOf": {
                "@type": "@id",
            },
            "methodID": {
                "@type": "@id",
            },
            "derivationID": {
                "@type": "@id",
            },
        }
    )

    def filter_uncertaintyComponent(self, **kwargs) -> list[UncertaintyComponent]:
        """Filters the uncertaintyComponent attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[UncertaintyComponent]: The filtered list of UncertaintyComponent objects
        """

        return FilterWrapper[UncertaintyComponent](self.uncertaintyComponent, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_uncertaintyComponent(
        self,
        name: str,
        correlationScope: CorrelationScope,
        description: Optional[str]= None,
        value: Optional[float]= None,
        relativeValue: Optional[float]= None,
        type: Optional[UncertaintyType]= None,
        evaluationType: Optional[EvaluationType]= None,
        **kwargs,
    ):
        params = {
            "name": name,
            "correlationScope": correlationScope,
            "description": description,
            "value": value,
            "relativeValue": relativeValue,
            "type": type,
            "evaluationType": evaluationType
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.uncertaintyComponent.append(
            UncertaintyComponent(**params)
        )

        return self.uncertaintyComponent[-1]


class Domain(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    min: Optional[float] = Field(
        default=None,
        description="""Lower bound (inclusive).""",
    )
    max: Optional[float] = Field(
        default=None,
        description="""Upper bound (inclusive).""",
    )
    discreteValues: list[float] = Field(
        default_factory=list,
        description="""Optional explicit set of allowed values for a
        discrete axis. Mutually exclusive with
        min/max.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Domain/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Domain",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class ReferenceState(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    temperature: Optional[float] = Field(
        default=None,
        description="""Reference temperature.""",
    )
    temperatureUnit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Unit of .""",
    )
    pressure: Optional[float] = Field(
        default=None,
        description="""Reference pressure.""",
    )
    pressureUnit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Unit of .""",
    )
    standardState: Optional[str] = Field(
        default=None,
        description="""Standard-state convention (e.g. 'pure liquid',
        'infinite dilution', 'ideal gas, 1 bar').""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:ReferenceState/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:ReferenceState",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class MolarBasis(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    description: Optional[str] = Field(
        default=None,
        description="""Human-readable statement of the basis (e.g. 'one
        mole of DES = 1 ChCl + 2 glycerol').""",
    )
    constituent: list[MolarBasisConstituent] = Field(
        default_factory=list,
        description="""The formula unit counted as one mole: each
        true compound with its stoichiometric
        coefficient.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:MolarBasis/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:MolarBasis",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )

    def filter_constituent(self, **kwargs) -> list[MolarBasisConstituent]:
        """Filters the constituent attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[MolarBasisConstituent]: The filtered list of MolarBasisConstituent objects
        """

        return FilterWrapper[MolarBasisConstituent](self.constituent, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_constituent(
        self,
        compoundID: str,
        stoichiometricCoefficient: float,
        **kwargs,
    ):
        params = {
            "compoundID": compoundID,
            "stoichiometricCoefficient": stoichiometricCoefficient
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.constituent.append(
            MolarBasisConstituent(**params)
        )

        return self.constituent[-1]

class MolarBasisConstituent(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    compoundID: str = Field(
        default=...,
        description="""References a Compound. MUST resolve.""",
    )
    stoichiometricCoefficient: float = Field(
        default=...,
        description="""Moles of this compound per mole of the formula
        unit. MUST be > 0.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:MolarBasisConstituent/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:MolarBasisConstituent",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "compoundID": {
                "@type": "@id",
            },
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class DataSet(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    datasetID: str = Field(
        default=...,
        description="""Document-unique identifier.""",
    )
    systemID: str = Field(
        default=...,
        description="""References the System characterized. MUST resolve.""",
    )
    stateSpaceID: str = Field(
        default=...,
        description="""References the StateSpace this dataset samples.
        MUST resolve to a document-level
        StateSpace.""",
    )
    name: Optional[str] = Field(
        default=None,
        description="""Optional human-readable name (e.g. 'Densities of
        Glyceline/water, Table 2').""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Optional free-text description; also the place
        for source metadata without a dedicated
        field (compiler, contributor, experimental
        purpose).""",
    )
    methodID: Optional[str] = Field(
        default=None,
        description="""References the document-level Method that is the
        default context for all measurements in
        this dataset. Overridable per Dimension
        (Dimension.methodID) for property-specific
        instruments.""",
    )
    citation: Optional[Citation] = Field(
        default=None,
        description="""Optional. Overrides the document-level citation
        for this dataset's data.""",
    )
    series: list[Series] = Field(
        default_factory=list,
        description="""One or more series, each a set of measurements on
        one physical sample.""",
    )
    fittedModel: list[FittedModel] = Field(
        default_factory=list,
        description="""Optional. Empirical property correlations fitted
        to measurements in this dataset (per-
        composition or across several series),
        with their jointly estimated parameters,
        covariance, and diagnostics. See the
        Analysis layer.""",
    )
    curation: Optional[Curation] = Field(
        default=None,
        description="""Optional. Overrides the document-level curation
        context for this dataset (e.g. this table
        was LLM-extracted while the rest of the
        document was imported from ThermoML).""",
    )
    externalReference: list[ExternalReference] = Field(
        default_factory=list,
        description="""DataSet-level links (e.g. to a parent campaign).""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:DataSet/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:DataSet",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "datasetID": {
                "@type": "@id",
            },
            "systemID": {
                "@type": "@id",
            },
            "stateSpaceID": {
                "@type": "@id",
            },
            "methodID": {
                "@type": "@id",
            },
        }
    )

    def filter_series(self, **kwargs) -> list[Series]:
        """Filters the series attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Series]: The filtered list of Series objects
        """

        return FilterWrapper[Series](self.series, **kwargs).filter()

    def filter_fittedModel(self, **kwargs) -> list[FittedModel]:
        """Filters the fittedModel attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[FittedModel]: The filtered list of FittedModel objects
        """

        return FilterWrapper[FittedModel](self.fittedModel, **kwargs).filter()

    def filter_externalReference(self, **kwargs) -> list[ExternalReference]:
        """Filters the externalReference attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ExternalReference]: The filtered list of ExternalReference objects
        """

        return FilterWrapper[ExternalReference](self.externalReference, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_series(
        self,
        seriesID: str,
        description: Optional[str]= None,
        condition: list[Condition]= [],
        replicateGroup: Optional[str]= None,
        phase: Optional[Phase]= None,
        sampleID: Optional[str]= None,
        sampleStorage: Optional[SampleStorage]= None,
        externalReference: list[ExternalReference]= [],
        datapoint: list[DataPoint]= [],
        **kwargs,
    ):
        params = {
            "seriesID": seriesID,
            "description": description,
            "condition": condition,
            "replicateGroup": replicateGroup,
            "phase": phase,
            "sampleID": sampleID,
            "sampleStorage": sampleStorage,
            "externalReference": externalReference,
            "datapoint": datapoint
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.series.append(
            Series(**params)
        )

        return self.series[-1]


    def add_to_fittedModel(
        self,
        modelID: str,
        name: Optional[str]= None,
        modelEquation: Optional[str]= None,
        fittedQuantity: Optional[QuantityKind]= None,
        variable: list[ModelVariable]= [],
        operationType: Optional[OperationType]= None,
        parameter: list[FittedParameter]= [],
        covariance: list[float]= [],
        appliesTo: list[Condition]= [],
        domain: Optional[Domain]= None,
        sourceSeries: list[str]= [],
        sourceDatapoint: list[str]= [],
        parameterDefinition: list[KeyValue]= [],
        qualityMetric: list[KeyValue]= [],
        nPoints: Optional[int]= None,
        software: Optional[str]= None,
        softwareVersion: Optional[str]= None,
        description: Optional[str]= None,
        externalReference: list[ExternalReference]= [],
        **kwargs,
    ):
        params = {
            "modelID": modelID,
            "name": name,
            "modelEquation": modelEquation,
            "fittedQuantity": fittedQuantity,
            "variable": variable,
            "operationType": operationType,
            "parameter": parameter,
            "covariance": covariance,
            "appliesTo": appliesTo,
            "domain": domain,
            "sourceSeries": sourceSeries,
            "sourceDatapoint": sourceDatapoint,
            "parameterDefinition": parameterDefinition,
            "qualityMetric": qualityMetric,
            "nPoints": nPoints,
            "software": software,
            "softwareVersion": softwareVersion,
            "description": description,
            "externalReference": externalReference
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.fittedModel.append(
            FittedModel(**params)
        )

        return self.fittedModel[-1]


    def add_to_externalReference(
        self,
        referenceID: Optional[str]= None,
        type: Optional[ReferenceType]= None,
        identifier: Optional[str]= None,
        description: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "referenceID": referenceID,
            "type": type,
            "identifier": identifier,
            "description": description
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.externalReference.append(
            ExternalReference(**params)
        )

        return self.externalReference[-1]

class Series(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    seriesID: str = Field(
        default=...,
        description="""Document-unique identifier.""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Optional free-text note on this sample.""",
    )
    condition: list[Condition] = Field(
        default_factory=list,
        description="""The quantities held fixed across every DataPoint
        in this series — always including the
        sample's composition (its entries bound
        to the declared composition axes via
        CompositionEntry.dimensionID), and any
        state variable not varied within the
        series (e.g. pressure for an isobaric T-
        scan). A quantity that appears here MUST
        NOT also appear as an input dimension
        used with varying values in this series'
        DataPoints.""",
    )
    replicateGroup: Optional[str] = Field(
        default=None,
        description="""Optional grouping key. Series sharing the
        same replicateGroup are independent
        realizations of nominally the same
        experiment (separate preparations of
        the same composition and conditions).
        Distinguishes sample-to-sample (epistemic)
        from within-sample (aleatoric) variation.
        Scope: unique within the enclosing
        DataSet.""",
    )
    phase: Optional[Phase] = Field(
        default=None,
        description="""The macroscopic phase state of the sample in this
        series. For a single-phase sample, set it
        here. For coexisting phases (VLE / LLE /
        SLE), leave unset and use per-DataPoint
        phase coupling via .""",
    )
    sampleID: Optional[str] = Field(
        default=None,
        description="""References the document-level Sample this series
        was measured on. MUST resolve. Several
        series may reference one sample (e.g.
        density and viscosity measured on the same
        batch in two datasets); series measured on
        different preparations reference different
        samples. Optional, but recommended
        whenever anything is known about the
        sample's preparation or source chemicals.""",
    )
    sampleStorage: Optional[SampleStorage] = Field(
        default=None,
        description="""How the sample was stored between preparation and
        measurement. Optional.""",
    )
    externalReference: list[ExternalReference] = Field(
        default_factory=list,
        description="""Series-level links (e.g. to the EnzymeML run
        performed in this exact medium, or a
        spectral file for this sample).""",
    )
    datapoint: list[DataPoint] = Field(
        default_factory=list,
        description="""The individual equilibrium measurements.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Series/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Series",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "seriesID": {
                "@type": "@id",
            },
            "sampleID": {
                "@type": "@id",
            },
        }
    )

    def filter_condition(self, **kwargs) -> list[Condition]:
        """Filters the condition attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Condition]: The filtered list of Condition objects
        """

        return FilterWrapper[Condition](self.condition, **kwargs).filter()

    def filter_externalReference(self, **kwargs) -> list[ExternalReference]:
        """Filters the externalReference attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ExternalReference]: The filtered list of ExternalReference objects
        """

        return FilterWrapper[ExternalReference](self.externalReference, **kwargs).filter()

    def filter_datapoint(self, **kwargs) -> list[DataPoint]:
        """Filters the datapoint attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[DataPoint]: The filtered list of DataPoint objects
        """

        return FilterWrapper[DataPoint](self.datapoint, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_condition(
        self,
        conditionID: str,
        dimensionID: Optional[str]= None,
        quantity: Optional[QuantityKind]= None,
        value: Optional[float]= None,
        unit: Optional[UnitDefinition]= None,
        uncertainty: Optional[Uncertainty]= None,
        appliesTo: Optional[str]= None,
        phase: Optional[Phase]= None,
        constraint: Optional[StateConstraint]= None,
        composition: Optional[Composition]= None,
        **kwargs,
    ):
        params = {
            "conditionID": conditionID,
            "dimensionID": dimensionID,
            "quantity": quantity,
            "value": value,
            "unit": unit,
            "uncertainty": uncertainty,
            "appliesTo": appliesTo,
            "phase": phase,
            "constraint": constraint,
            "composition": composition
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.condition.append(
            Condition(**params)
        )

        return self.condition[-1]


    def add_to_externalReference(
        self,
        referenceID: Optional[str]= None,
        type: Optional[ReferenceType]= None,
        identifier: Optional[str]= None,
        description: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "referenceID": referenceID,
            "type": type,
            "identifier": identifier,
            "description": description
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.externalReference.append(
            ExternalReference(**params)
        )

        return self.externalReference[-1]


    def add_to_datapoint(
        self,
        datapointID: str,
        inputValue: list[DimensionValue]= [],
        outputValue: list[DimensionValue]= [],
        phaseGroup: Optional[str]= None,
        observedPhase: Optional[Phase]= None,
        observedPhaseOf: Optional[str]= None,
        derivationID: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "datapointID": datapointID,
            "inputValue": inputValue,
            "outputValue": outputValue,
            "phaseGroup": phaseGroup,
            "observedPhase": observedPhase,
            "observedPhaseOf": observedPhaseOf,
            "derivationID": derivationID
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.datapoint.append(
            DataPoint(**params)
        )

        return self.datapoint[-1]

class Condition(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    conditionID: str = Field(
        default=...,
        description="""Identifier unique within its Series.""",
    )
    dimensionID: Optional[str] = Field(
        default=None,
        description="""Scalar form: if the fixed quantity corresponds
        to a declared input dimension of the
        dataset's StateSpace, this reference
        is REQUIRED and names it. Consumers
        assemble the full input vector by joining
        condition values, composition entries
        (CompositionEntry.dimensionID), and
        DataPoint input values on dimensionID —
        no quantity-matching heuristics. Omitted
        for fixed quantities that are not part of
        the state-space signature (pure metadata
        conditions) and for the composition form,
        whose binding is per entry.""",
    )
    quantity: Optional[QuantityKind] = Field(
        default=None,
        description="""For the scalar form: the quantity held fixed.
        Mutually exclusive with .""",
    )
    value: Optional[float] = Field(
        default=None,
        description="""For the scalar form: the fixed value.""",
    )
    unit: Optional[UnitDefinition] = Field(
        default=None,
        description="""For the scalar form: the unit of . Required with
        the scalar form.""",
    )
    uncertainty: Optional[Uncertainty] = Field(
        default=None,
        description="""Optional GUM-aligned uncertainty on the scalar
        value.""",
    )
    appliesTo: Optional[str] = Field(
        default=None,
        description="""For the scalar form, when the quantity is
        component-specific: the Compound it refers
        to.""",
    )
    phase: Optional[Phase] = Field(
        default=None,
        description="""Optional, scalar form only: the phase the fixed
        quantity refers to, for phase-resolved
        conditions. Forbidden when is set — the
        referenced Dimension already carries the
        phase.""",
    )
    constraint: Optional[StateConstraint] = Field(
        default=None,
        description="""For the constraint form: the physical constraint
        that fixes the quantity named by , in
        place of a numeric value (e.g. quantity
        PRESSURE with constraint SATURATION — the
        pressure is the mixture's saturation vapor
        pressure at each point's temperature).
        Mutually exclusive with / and .""",
    )
    composition: Optional[Composition] = Field(
        default=None,
        description="""For the composition form: the full multi-component
        composition. Mutually exclusive with
        quantity/value/unit.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Condition/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Condition",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "conditionID": {
                "@type": "@id",
            },
            "dimensionID": {
                "@type": "@id",
            },
            "quantity": "qudt:hasQuantityKind",
            "appliesTo": {
                "@type": "@id",
            },
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class Composition(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    type: CompositionType = Field(
        default=...,
        description="""The kind of fraction used by every entry (mole /
        mass / volume fraction).""",
    )
    compositionID: Optional[str] = Field(
        default=None,
        description="""Identifier unique within its Condition.""",
    )
    closure: Optional[CompositionClosure] = Field(
        default=None,
        description="""Completeness status of this composition. COMPLETE
        (or absent) asserts the entries sum to 1
        within tolerance. The other values mark
        an intentionally partial composition the
        ingest could not close — only one of n
        mole fractions given (UNDER_DETERMINED),
        missing densities for a volume/
        concentration basis (NEEDS_DENSITY), or a
        multi-solvent molality whose solvent split
        is unknown (MULTI_SOLVENT_MOLALITY) — for
        which the entries sum to less than one and
        this MUST NOT be reported as an error.""",
    )
    waterBasis: Optional[WaterBasis] = Field(
        default=None,
        description="""Whether residual water is accounted for. NOMINAL
        (or absent): fractions as weighed;
        residual water is not an entry and lives
        in the Preparation / SampleStorage /
        PurificationStep water measurements.
        WATER_INCLUDED: analytically determined
        water (e.g. Karl Fischer) is an explicit
        water entry and the other fractions
        are renormalized. A weighed hydrate is
        expanded to anhydrous compound + water
        entries with the hydrate basis recorded
        via / ; a hydrate persisting as such in
        the fluid is its own Compound.""",
    )
    phase: Optional[Phase] = Field(
        default=None,
        description="""Optional. The phase this composition describes,
        for phase-resolved fixed compositions.
        Absent means the overall (feed / whole-
        sample) composition.""",
    )
    entry: list[CompositionEntry] = Field(
        default_factory=list,
        description="""One entry per compound present with non-zero
        fraction. The sum of all entry values MUST
        equal 1 within tolerance when is COMPLETE
        or absent. Every entry value MUST be > 0.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Composition/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Composition",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "compositionID": {
                "@type": "@id",
            },
        }
    )

    def filter_entry(self, **kwargs) -> list[CompositionEntry]:
        """Filters the entry attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[CompositionEntry]: The filtered list of CompositionEntry objects
        """

        return FilterWrapper[CompositionEntry](self.entry, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_entry(
        self,
        compoundID: str,
        value: float,
        dimensionID: Optional[str]= None,
        uncertainty: Optional[Uncertainty]= None,
        sourceBasis: Optional[str]= None,
        sourceValue: Optional[float]= None,
        sourceUnit: Optional[UnitDefinition]= None,
        **kwargs,
    ):
        params = {
            "compoundID": compoundID,
            "value": value,
            "dimensionID": dimensionID,
            "uncertainty": uncertainty,
            "sourceBasis": sourceBasis,
            "sourceValue": sourceValue,
            "sourceUnit": sourceUnit
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.entry.append(
            CompositionEntry(**params)
        )

        return self.entry[-1]

class CompositionEntry(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    compoundID: str = Field(
        default=...,
        description="""References a Compound. MUST be a component of the
        Series' system. MUST be unique within the
        Composition.""",
    )
    value: float = Field(
        default=...,
        description="""The fraction, in the units given by
        Composition.type. MUST be > 0.""",
    )
    dimensionID: Optional[str] = Field(
        default=None,
        description="""References the input Dimension that declares this
        coordinate in the dataset's StateSpace
        (quantity = the composition's type,
        appliesTo = this entry's compound).
        REQUIRED when the dataset declares that
        axis — which the v3.3 signature rule
        mandates for all composition coordinates
        of the state — so that input-vector
        assembly is a pure ID join, exactly as
        for scalar conditions. Omitted only in
        contexts where no state space is in scope.""",
    )
    uncertainty: Optional[Uncertainty] = Field(
        default=None,
        description="""Optional GUM-aligned uncertainty on the fraction.""",
    )
    sourceBasis: Optional[str] = Field(
        default=None,
        description="""Provenance for a converted composition. When
        this entry's value was derived from a
        different basis (e.g. the source reported
        a mass fraction or molality and it was
        canonicalised to a mole fraction), this
        records the original QuantityKind (e.g.
        'mass_fraction', 'molality'). Absent
        when the value was reported directly in
        Composition.type.""",
    )
    sourceValue: Optional[float] = Field(
        default=None,
        description="""The original numeric value in the source basis,
        preserved verbatim so the conversion is
        auditable and reversible. Only meaningful
        together with sourceBasis.""",
    )
    sourceUnit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Unit of sourceValue when the source basis is
        dimensional (e.g. 'mol/kg' for molality).
        Omitted for dimensionless source bases.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:CompositionEntry/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:CompositionEntry",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "compoundID": {
                "@type": "@id",
            },
            "dimensionID": {
                "@type": "@id",
            },
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class DataPoint(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    datapointID: str = Field(
        default=...,
        description="""Document-unique identifier. Referenced document-
        wide (Derivation.sourceDatapoint,
        FittedModel.sourceDatapoint), so series-
        local uniqueness is not enough.""",
    )
    inputValue: list[DimensionValue] = Field(
        default_factory=list,
        description="""One entry per input dimension that VARIES within
        this series. Input dimensions held fixed
        for the series appear in Series.condition
        instead, not here. Together, the condition
        values and these input values fully locate
        the point in state space.""",
    )
    outputValue: list[DimensionValue] = Field(
        default_factory=list,
        description="""One entry per measured output dimension. Sparse
        output is allowed: not every property
        need be measured at every point. An empty
        list combined with a failure phase (e.g.
        CRYSTALLIZED) records an attempted-but-
        impossible measurement.""",
    )
    phaseGroup: Optional[str] = Field(
        default=None,
        description="""Optional. DataPoints sharing a phaseGroup
        value are the coexisting phases of ONE
        equilibrium state (VLE / LLE / SLE),
        measured at the same conditions but
        in different phases. The phase of each
        such point is carried by its output
        dimensions' . All DataPoints in a
        phaseGroup MUST share identical input/
        condition coordinates. Scope: within
        one Series — coexisting phases of one
        equilibrium state always belong to the
        same physical sample. The preferred
        encoding for coexisting phases is a
        SINGLE DataPoint with phase-differentiated
        dimensions; when phaseGroup is used
        instead, each member point carries the
        values of exactly one phase — a phaseGroup
        member MUST NOT itself hold values on
        dimensions of more than one phase (no
        mixed encodings).""",
    )
    observedPhase: Optional[Phase] = Field(
        default=None,
        description="""Optional. The phase state observed at this
        specific point, overriding Series.phase
        (e.g. CRYSTALLIZED at the lowest
        temperatures of a T-scan). Combined with
        an empty outputValue list, this records an
        attempted-but-impossible measurement.""",
    )
    observedPhaseOf: Optional[str] = Field(
        default=None,
        description="""Optional. The Compound constituting the observed
        phase (e.g. which component crystallized).
        Only valid together with .""",
    )
    derivationID: Optional[str] = Field(
        default=None,
        description="""Optional. References a document-level Derivation
        when the whole point is non-primary
        (obtained by fitting, inference,
        prediction, or aggregation rather than
        direct measurement). For a whole derived
        column use Dimension.derivationID; for a
        single value, DimensionValue.derivationID.
        The most specific reference wins.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:DataPoint/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:DataPoint",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "datapointID": {
                "@type": "@id",
            },
            "observedPhaseOf": {
                "@type": "@id",
            },
            "derivationID": {
                "@type": "@id",
            },
        }
    )

    def filter_inputValue(self, **kwargs) -> list[DimensionValue]:
        """Filters the inputValue attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[DimensionValue]: The filtered list of DimensionValue objects
        """

        return FilterWrapper[DimensionValue](self.inputValue, **kwargs).filter()

    def filter_outputValue(self, **kwargs) -> list[DimensionValue]:
        """Filters the outputValue attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[DimensionValue]: The filtered list of DimensionValue objects
        """

        return FilterWrapper[DimensionValue](self.outputValue, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_inputValue(
        self,
        dimensionID: str,
        value: float,
        limitType: Optional[LimitType]= None,
        reportedDigits: Optional[int]= None,
        uncertainty: Optional[Uncertainty]= None,
        derivationID: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "dimensionID": dimensionID,
            "value": value,
            "limitType": limitType,
            "reportedDigits": reportedDigits,
            "uncertainty": uncertainty,
            "derivationID": derivationID
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.inputValue.append(
            DimensionValue(**params)
        )

        return self.inputValue[-1]


    def add_to_outputValue(
        self,
        dimensionID: str,
        value: float,
        limitType: Optional[LimitType]= None,
        reportedDigits: Optional[int]= None,
        uncertainty: Optional[Uncertainty]= None,
        derivationID: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "dimensionID": dimensionID,
            "value": value,
            "limitType": limitType,
            "reportedDigits": reportedDigits,
            "uncertainty": uncertainty,
            "derivationID": derivationID
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.outputValue.append(
            DimensionValue(**params)
        )

        return self.outputValue[-1]


class DimensionValue(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    dimensionID: str = Field(
        default=...,
        description="""References a Dimension in the dataset's
        StateSpace. MUST resolve.""",
    )
    value: float = Field(
        default=...,
        description="""The numerical value, in the unit declared by the
        referenced Dimension.""",
    )
    limitType: Optional[LimitType] = Field(
        default=None,
        description="""Optional; defaults to EXACT. UPPER_BOUND /
        LOWER_BOUND encode censored values
        ('solubility < x'). Bounded values MUST
        NOT be consumed as exact observations.""",
    )
    reportedDigits: Optional[int] = Field(
        default=None,
        description="""Optional. Significant digits as reported in the
        source. Preserves reported precision for
        faithful round-trip export (ThermoML n _ *
        _ digits).""",
    )
    uncertainty: Optional[Uncertainty] = Field(
        default=None,
        description="""Optional GUM-aligned uncertainty.""",
    )
    derivationID: Optional[str] = Field(
        default=None,
        description="""Optional. References a document-level Derivation
        for THIS value alone, overriding any
        Dimension- or DataPoint-level reference
        (most specific wins). Use for single
        non-primary values inside an otherwise
        measured point.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:DimensionValue/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:DimensionValue",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "dimensionID": {
                "@type": "@id",
            },
            "derivationID": {
                "@type": "@id",
            },
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class Method(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    methodID: str = Field(
        default=...,
        description="""Document-unique identifier.""",
    )
    type: Optional[MethodType] = Field(
        default=None,
        description="""Coarse classification of how the data were
        generated.""",
    )
    name: Optional[str] = Field(
        default=None,
        description="""Specific technique or instrument (e.g. 'Anton Paar
        DMA 4500 M', 'PC-SAFT EoS').""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Free text: instrument model, calibration, sample
        cell, simulation protocol, fitting model,
        etc.""",
    )
    software: Optional[str] = Field(
        default=None,
        description="""Software name and version, for computational
        methods.""",
    )
    parameter: list[KeyValue] = Field(
        default_factory=list,
        description="""Fixed instrument or protocol settings that qualify
        the measured values (wavelength of a
        refractometer, shear rate of a rheometer,
        DSC heating rate, calibration fluid).
        Use KeyValue.unit and numericValue for
        dimensional settings. A setting that is
        genuinely scanned is an input dimension
        of the state space instead (WAVELENGTH,
        FREQUENCY, SHEAR_RATE), and a key here
        MUST NOT duplicate a quantity declared
        as a dimension of a dataset using this
        method. A pH measured in a non-aqueous
        medium (a deep eutectic solvent) is not
        on the aqueous scale: its method carries
        the key with the value 'apparent', and
        the electrode, calibration buffers and any
        dilution are stated in .""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Method/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Method",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "methodID": {
                "@type": "@id",
            },
        }
    )

    def filter_parameter(self, **kwargs) -> list[KeyValue]:
        """Filters the parameter attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[KeyValue]: The filtered list of KeyValue objects
        """

        return FilterWrapper[KeyValue](self.parameter, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_parameter(
        self,
        name: Optional[str]= None,
        value: Optional[str]= None,
        numericValue: Optional[float]= None,
        unit: Optional[UnitDefinition]= None,
        **kwargs,
    ):
        params = {
            "name": name,
            "value": value,
            "numericValue": numericValue,
            "unit": unit
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.parameter.append(
            KeyValue(**params)
        )

        return self.parameter[-1]

class Derivation(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    derivationID: str = Field(
        default=...,
        description="""Document-unique identifier.""",
    )
    operationType: OperationType = Field(
        default=...,
        description="""Coarse category of the operation.""",
    )
    operationName: Optional[str] = Field(
        default=None,
        description="""Specific operation (e.g. 'redlich_kister_fit',
        'NUTS_posterior_mean',
        'inverse_variance_weighted_mean').""",
    )
    sourceDatapoint: list[str] = Field(
        default_factory=list,
        description="""Internal datapointIDs consumed. MUST resolve.""",
    )
    sourceSeries: list[str] = Field(
        default_factory=list,
        description="""Internal seriesIDs whose points were consumed.
        MUST resolve.""",
    )
    sourceFittedModel: list[str] = Field(
        default_factory=list,
        description="""Internal modelIDs of FittedModels this point
        was produced from (e.g. a smoothed or
        interpolated value evaluated from a fitted
        correlation). MUST resolve.""",
    )
    sourceDimension: list[str] = Field(
        default_factory=list,
        description="""dimensionIDs of axes whose values of the SAME
        DataPoint were consumed, for row-wise
        derivations (e.g. V^E computed from the
        measured ρ of the same row). Resolved
        against the state space of each dataset
        the derivation is referenced from.""",
    )
    externalSource: list[ExternalReference] = Field(
        default_factory=list,
        description="""External data consumed (other publications, model
        repositories, prediction services).""",
    )
    parameter: list[KeyValue] = Field(
        default_factory=list,
        description="""Operation parameters and hyperparameters (model
        formula, priors, weighting, MCMC settings,
        …).""",
    )
    qualityMetric: list[KeyValue] = Field(
        default_factory=list,
        description="""Fit / inference diagnostics (RMSE, R², reduced χ²,
        R-hat, ESS, log-likelihood, …).""",
    )
    software: Optional[str] = Field(
        default=None,
        description="""Software used.""",
    )
    softwareVersion: Optional[str] = Field(
        default=None,
        description="""Version string.""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Free-text context.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Derivation/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Derivation",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "derivationID": {
                "@type": "@id",
            },
            "sourceDatapoint": {
                "@type": "@id",
            },
            "sourceSeries": {
                "@type": "@id",
            },
            "sourceFittedModel": {
                "@type": "@id",
            },
            "sourceDimension": {
                "@type": "@id",
            },
        }
    )

    def filter_externalSource(self, **kwargs) -> list[ExternalReference]:
        """Filters the externalSource attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ExternalReference]: The filtered list of ExternalReference objects
        """

        return FilterWrapper[ExternalReference](self.externalSource, **kwargs).filter()

    def filter_parameter(self, **kwargs) -> list[KeyValue]:
        """Filters the parameter attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[KeyValue]: The filtered list of KeyValue objects
        """

        return FilterWrapper[KeyValue](self.parameter, **kwargs).filter()

    def filter_qualityMetric(self, **kwargs) -> list[KeyValue]:
        """Filters the qualityMetric attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[KeyValue]: The filtered list of KeyValue objects
        """

        return FilterWrapper[KeyValue](self.qualityMetric, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_externalSource(
        self,
        referenceID: Optional[str]= None,
        type: Optional[ReferenceType]= None,
        identifier: Optional[str]= None,
        description: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "referenceID": referenceID,
            "type": type,
            "identifier": identifier,
            "description": description
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.externalSource.append(
            ExternalReference(**params)
        )

        return self.externalSource[-1]


    def add_to_parameter(
        self,
        name: Optional[str]= None,
        value: Optional[str]= None,
        numericValue: Optional[float]= None,
        unit: Optional[UnitDefinition]= None,
        **kwargs,
    ):
        params = {
            "name": name,
            "value": value,
            "numericValue": numericValue,
            "unit": unit
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.parameter.append(
            KeyValue(**params)
        )

        return self.parameter[-1]


    def add_to_qualityMetric(
        self,
        name: Optional[str]= None,
        value: Optional[str]= None,
        numericValue: Optional[float]= None,
        unit: Optional[UnitDefinition]= None,
        **kwargs,
    ):
        params = {
            "name": name,
            "value": value,
            "numericValue": numericValue,
            "unit": unit
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.qualityMetric.append(
            KeyValue(**params)
        )

        return self.qualityMetric[-1]


class KeyValue(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    name: Optional[str] = Field(
        default=None,
        description="""Parameter or metric name.""",
    )
    value: Optional[str] = Field(
        default=None,
        description="""Value serialized as a string; numeric values use a
        decimal point and ASCII digits.""",
    )
    numericValue: Optional[float] = Field(
        default=None,
        description="""Optional numeric mirror of when it is a number.
        Enables typed, indexable queries on
        parameters and quality metrics (e.g. R-hat
        < 1.01) without string casting.""",
    )
    unit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Optional unit, when the value is a dimensional
        quantity.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:KeyValue/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:KeyValue",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class ExternalReference(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    referenceID: Optional[str] = Field(
        default=None,
        description="""Document-unique identifier.""",
    )
    type: Optional[ReferenceType] = Field(
        default=None,
        description="""The target system / record type.""",
    )
    identifier: Optional[str] = Field(
        default=None,
        description="""The ID, URI, or URL in the target system.""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Optional human-readable note.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:ExternalReference/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:ExternalReference",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "referenceID": {
                "@type": "@id",
            },
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class Sample(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    sampleID: str = Field(
        default=...,
        description="""Document-unique identifier (the batch identifier).""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Optional free-text note on the sample.""",
    )
    preparedAt: Optional[str] = Field(
        default=None,
        description="""When the sample was prepared, ISO 8601 date or
        date-time (e.g. '2026-03-14', '2026-03-
        14T10:30'). With the storage duration of
        a series it states how old the sample was
        when measured.""",
    )
    derivedFrom: Optional[str] = Field(
        default=None,
        description="""The sampleID of the sample this one was obtained
        from — the recovered solvent of the
        previous reuse cycle, a re-dried or
        diluted batch. MUST resolve; the chain
        MUST NOT return to a sample.""",
    )
    reuseCycle: Optional[int] = Field(
        default=None,
        description="""The reuse cycle this sample stands for: 0 (or
        absent) for a freshly prepared solvent, n
        for the solvent recovered after its n-th
        use. From cycle 1 on, names the sample of
        the previous cycle.""",
    )
    recoveryMethod: Optional[str] = Field(
        default=None,
        description="""How the sample was recovered from the previous
        cycle (e.g. 'product extracted with ethyl
        acetate, 3 × 5 mL; solvent vacuum-dried 2
        h at 333 K').""",
    )
    recoveredFraction: Optional[float] = Field(
        default=None,
        description="""Recovered mass of the sample as a fraction of the
        mass of the sample it was derived from, in
        (0, 1 .""",
    )
    preparation: Optional[Preparation] = Field(
        default=None,
        description="""How the sample was prepared and from which lots.""",
    )
    externalReference: list[ExternalReference] = Field(
        default_factory=list,
        description="""Sample-level links (e.g. an NMR spectrum of the
        batch, an XDL preparation protocol).""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Sample/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Sample",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "sampleID": {
                "@type": "@id",
            },
            "derivedFrom": {
                "@type": "@id",
            },
        }
    )

    def filter_externalReference(self, **kwargs) -> list[ExternalReference]:
        """Filters the externalReference attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ExternalReference]: The filtered list of ExternalReference objects
        """

        return FilterWrapper[ExternalReference](self.externalReference, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_externalReference(
        self,
        referenceID: Optional[str]= None,
        type: Optional[ReferenceType]= None,
        identifier: Optional[str]= None,
        description: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "referenceID": referenceID,
            "type": type,
            "identifier": identifier,
            "description": description
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.externalReference.append(
            ExternalReference(**params)
        )

        return self.externalReference[-1]

class Preparation(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    method: Optional[str] = Field(
        default=None,
        description="""Preparation procedure name (e.g. 'gravimetric
        mixing').""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Free-text step-by-step protocol.""",
    )
    temperature: Optional[float] = Field(
        default=None,
        description="""Temperature during preparation.""",
    )
    temperatureUnit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Unit of .""",
    )
    atmosphere: Optional[str] = Field(
        default=None,
        description="""Atmosphere during preparation (e.g. 'N2', 'Ar',
        'air', 'vacuum'). Important for moisture-
        sensitive systems.""",
    )
    dryingProcedure: Optional[str] = Field(
        default=None,
        description="""Drying/purity treatment of components before
        mixing.""",
    )
    waterContent: Optional[float] = Field(
        default=None,
        description="""Measured water content of the sample just after
        preparation.""",
    )
    waterContentUnit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Unit of (e.g. mass fraction, ppm).""",
    )
    purityControl: Optional[str] = Field(
        default=None,
        description="""Analytical checks performed (e.g. 'Karl Fischer
        titration', 'NMR purity').""",
    )
    sourceLot: list[str] = Field(
        default_factory=list,
        description="""The lotIDs of the chemical lots ( ) mixed to
        prepare the sample. Each MUST resolve; a
        compound contributes at most one lot.""",
    )
    weighing: list[Weighing] = Field(
        default_factory=list,
        description="""The mass of each lot weighed in, the gravimetric
        basis of the sample's composition and of
        its uncertainty. Each names a lot of , at
        most once. Intentionally added water is a
        lot of water weighed in like any other.""",
    )
    nominalComposition: Optional[Composition] = Field(
        default=None,
        description="""The composition the sample was made to have:
        the molar ratio it was mixed at and the
        water added on purpose. Each entry keeps
        the stated number (a part of the ratio,
        a mass fraction of water) as its source
        value. It MUST NOT be WATER_INCLUDED: the
        composition the sample actually had, with
        the water it contained, belongs to each
        Series.""",
    )
    waterContentMethodID: Optional[str] = Field(
        default=None,
        description="""References the document-level Method that measured
        (e.g. coulometric Karl Fischer titration).
        MUST resolve.""",
    )
    externalReference: list[ExternalReference] = Field(
        default_factory=list,
        description="""Link to a detailed external protocol.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Preparation/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Preparation",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "sourceLot": {
                "@type": "@id",
            },
            "waterContentMethodID": {
                "@type": "@id",
            },
        }
    )

    def filter_weighing(self, **kwargs) -> list[Weighing]:
        """Filters the weighing attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Weighing]: The filtered list of Weighing objects
        """

        return FilterWrapper[Weighing](self.weighing, **kwargs).filter()

    def filter_externalReference(self, **kwargs) -> list[ExternalReference]:
        """Filters the externalReference attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ExternalReference]: The filtered list of ExternalReference objects
        """

        return FilterWrapper[ExternalReference](self.externalReference, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_weighing(
        self,
        lotID: str,
        mass: float,
        massUnit: UnitDefinition,
        balanceResolution: Optional[float]= None,
        **kwargs,
    ):
        params = {
            "lotID": lotID,
            "mass": mass,
            "massUnit": massUnit,
            "balanceResolution": balanceResolution
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.weighing.append(
            Weighing(**params)
        )

        return self.weighing[-1]


    def add_to_externalReference(
        self,
        referenceID: Optional[str]= None,
        type: Optional[ReferenceType]= None,
        identifier: Optional[str]= None,
        description: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "referenceID": referenceID,
            "type": type,
            "identifier": identifier,
            "description": description
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.externalReference.append(
            ExternalReference(**params)
        )

        return self.externalReference[-1]

class Weighing(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    lotID: str = Field(
        default=...,
        description="""The lot weighed in. MUST be listed in the
        preparation's .""",
    )
    mass: float = Field(
        default=...,
        description="""The weighed mass. MUST be positive.""",
    )
    massUnit: UnitDefinition = Field(
        default=...,
        description="""Unit of and of .""",
    )
    balanceResolution: Optional[float] = Field(
        default=None,
        description="""Readability of the balance, in . MUST be positive.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Weighing/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Weighing",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "lotID": {
                "@type": "@id",
            },
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class ChemicalLot(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    lotID: str = Field(
        default=...,
        description="""Document-unique identifier of the lot.""",
    )
    source: Optional[LotSource] = Field(
        default=None,
        description="""Origin of the material (commercial, synthesized,
        …).""",
    )
    supplier: Optional[str] = Field(
        default=None,
        description="""Supplier and grade as stated (e.g. 'Sigma-Aldrich,
        ≥ 99 %').""",
    )
    productNumber: Optional[str] = Field(
        default=None,
        description="""The supplier's product or catalogue number.""",
    )
    lotNumber: Optional[str] = Field(
        default=None,
        description="""The supplier's lot or batch number. Impurity
        profile and water content differ between
        lots of one product.""",
    )
    status: Optional[LotStatus] = Field(
        default=None,
        description="""Set when the source says why no lot is described
        (not described, no sample used, described
        in a previous paper).""",
    )
    step: list[PurificationStep] = Field(
        default_factory=list,
        description="""The purification history in order, from the
        material as received to the material as
        used. The last step that states a purity
        is the purity as used.""",
    )
    externalReference: list[ExternalReference] = Field(
        default_factory=list,
        description="""Links to a certificate of analysis or to an
        executable purification protocol (type
        XDL).""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:ChemicalLot/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:ChemicalLot",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "lotID": {
                "@type": "@id",
            },
        }
    )

    def filter_step(self, **kwargs) -> list[PurificationStep]:
        """Filters the step attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[PurificationStep]: The filtered list of PurificationStep objects
        """

        return FilterWrapper[PurificationStep](self.step, **kwargs).filter()

    def filter_externalReference(self, **kwargs) -> list[ExternalReference]:
        """Filters the externalReference attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ExternalReference]: The filtered list of ExternalReference objects
        """

        return FilterWrapper[ExternalReference](self.externalReference, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_step(
        self,
        step: int,
        purificationMethod: list[str]= [],
        purity: Optional[float]= None,
        purityBasis: Optional[CompositionType]= None,
        waterMassPercent: Optional[float]= None,
        waterMolePercent: Optional[float]= None,
        halideMassPercent: Optional[float]= None,
        halideMolePercent: Optional[float]= None,
        analysisMethod: list[str]= [],
        **kwargs,
    ):
        params = {
            "step": step,
            "purificationMethod": purificationMethod,
            "purity": purity,
            "purityBasis": purityBasis,
            "waterMassPercent": waterMassPercent,
            "waterMolePercent": waterMolePercent,
            "halideMassPercent": halideMassPercent,
            "halideMolePercent": halideMolePercent,
            "analysisMethod": analysisMethod
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.step.append(
            PurificationStep(**params)
        )

        return self.step[-1]


    def add_to_externalReference(
        self,
        referenceID: Optional[str]= None,
        type: Optional[ReferenceType]= None,
        identifier: Optional[str]= None,
        description: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "referenceID": referenceID,
            "type": type,
            "identifier": identifier,
            "description": description
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.externalReference.append(
            ExternalReference(**params)
        )

        return self.externalReference[-1]

class PurificationStep(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    step: int = Field(
        default=...,
        description="""Ordinal of the stage, starting at 1 (as received).""",
    )
    purificationMethod: list[str] = Field(
        default_factory=list,
        description="""Treatments applied in this stage, by name
        (ThermoML ePurifMethod term such as
        'Fractional distillation', or free text
        such as 'vacuum dried 48 h at 333 K').""",
    )
    purity: Optional[float] = Field(
        default=None,
        description="""Purity after this stage, in percent. MUST be in
        (0, 100 .""",
    )
    purityBasis: Optional[CompositionType] = Field(
        default=None,
        description="""Basis of (mole / mass / volume fraction).
        Absent when the source gives the purity
        in percent without a basis (ThermoML
        nUnknownPerCent).""",
    )
    waterMassPercent: Optional[float] = Field(
        default=None,
        description="""Water content, in mass percent.""",
    )
    waterMolePercent: Optional[float] = Field(
        default=None,
        description="""Water content, in mole percent.""",
    )
    halideMassPercent: Optional[float] = Field(
        default=None,
        description="""Halide content, in mass percent.""",
    )
    halideMolePercent: Optional[float] = Field(
        default=None,
        description="""Halide content, in mole percent.""",
    )
    analysisMethod: list[str] = Field(
        default_factory=list,
        description="""Methods used to determine the values of this stage
        (ThermoML ePurityAnalMethod term such as
        'Gas chromatography', or free text).""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:PurificationStep/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:PurificationStep",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class SampleStorage(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    container: Optional[str] = Field(
        default=None,
        description="""Storage vessel (e.g. 'sealed amber vial, PTFE
        cap').""",
    )
    atmosphere: Optional[str] = Field(
        default=None,
        description="""Storage atmosphere.""",
    )
    temperature: Optional[float] = Field(
        default=None,
        description="""Storage temperature.""",
    )
    temperatureUnit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Unit of .""",
    )
    lightExposure: Optional[str] = Field(
        default=None,
        description="""Light conditions (e.g. 'dark', 'amber vial').""",
    )
    duration: Optional[float] = Field(
        default=None,
        description="""Time between preparation and measurement.""",
    )
    durationUnit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Unit of (e.g. 'h', 'd').""",
    )
    waterContent: Optional[float] = Field(
        default=None,
        description="""Measured water content just before measurement,
        after storage. Comparing with
        Preparation.waterContent quantifies
        uptake.""",
    )
    waterContentUnit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Unit of .""",
    )
    waterContentMethodID: Optional[str] = Field(
        default=None,
        description="""References the document-level Method that
        measured . MUST resolve.""",
    )
    stabilityObservation: Optional[str] = Field(
        default=None,
        description="""Free-text observation about sample stability in
        storage.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:SampleStorage/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:SampleStorage",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "waterContentMethodID": {
                "@type": "@id",
            },
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class UnitDefinition(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    ucumCode: Optional[str] = Field(
        default=None,
        description="""Unified Code for Units of Measure, e.g. 'K',
        'Pa', 'Pa.s', 'kg/m3', 'mol/kg', 's',
        '1' (dimensionless). The canonical unit
        representation; provide it whenever
        possible.""",
    )
    name: Optional[str] = Field(
        default=None,
        description="""Optional human-readable label.""",
    )
    baseUnit: list[BaseUnit] = Field(
        default_factory=list,
        description="""Optional explicit SI decomposition.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:UnitDefinition/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:UnitDefinition",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "ucumCode": "qudt:ucumCode",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )

    def filter_baseUnit(self, **kwargs) -> list[BaseUnit]:
        """Filters the baseUnit attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[BaseUnit]: The filtered list of BaseUnit objects
        """

        return FilterWrapper[BaseUnit](self.baseUnit, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_baseUnit(
        self,
        kind: Optional[str]= None,
        exponent: Optional[int]= None,
        multiplier: Optional[float]= None,
        scale: Optional[float]= None,
        **kwargs,
    ):
        params = {
            "kind": kind,
            "exponent": exponent,
            "multiplier": multiplier,
            "scale": scale
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.baseUnit.append(
            BaseUnit(**params)
        )

        return self.baseUnit[-1]

class BaseUnit(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    kind: Optional[str] = Field(
        default=None,
        description="""Physical quantity (mass, length, time,
        temperature, …).""",
    )
    exponent: Optional[int] = Field(
        default=None,
        description="""Exponent on the base unit.""",
    )
    multiplier: Optional[float] = Field(
        default=None,
        description="""Numerical multiplier (e.g. 1000 for g→kg).""",
    )
    scale: Optional[float] = Field(
        default=None,
        description="""Power-of-ten scale factor, applied as 10^scale.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:BaseUnit/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:BaseUnit",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class Uncertainty(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    value: Optional[float] = Field(
        default=None,
        description="""The uncertainty magnitude, in the same unit as
        the quantity it qualifies. MUST be ≥ 0.
        Exactly one of , , or the lowerValue/
        upperValue pair is given.""",
    )
    relativeValue: Optional[float] = Field(
        default=None,
        description="""The uncertainty as a dimensionless fraction of
        the qualified value (e.g. 0.02 for u_r
        = 2 %), preserving relatively reported
        figures in their original form. MUST be ≥
        0. Consumers obtain the absolute magnitude
        as |value of the qualified quantity| ×
        relativeValue.""",
    )
    lowerValue: Optional[float] = Field(
        default=None,
        description="""Optional. Magnitude of the downward component of
        an asymmetric uncertainty. If set, MUST
        also be set and is omitted.""",
    )
    upperValue: Optional[float] = Field(
        default=None,
        description="""Optional. Upward component of an asymmetric
        uncertainty.""",
    )
    type: Optional[UncertaintyType] = Field(
        default=None,
        description="""Which kind of uncertainty this is.""",
    )
    coverageFactor: Optional[float] = Field(
        default=None,
        description="""The factor k for an expanded uncertainty
        (U = k·u_c). Required when type is
        EXPANDED_UNCERTAINTY.""",
    )
    coverageProbability: Optional[float] = Field(
        default=None,
        description="""Coverage probability in (0, 1), for confidence
        and credible intervals. Required for those
        types.""",
    )
    evaluationType: Optional[EvaluationType] = Field(
        default=None,
        description="""GUM Type A (statistical) vs Type B (a-priori)
        vs mixed.""",
    )
    degreesOfFreedom: Optional[float] = Field(
        default=None,
        description="""Effective degrees of freedom, if known.""",
    )
    source: Optional[str] = Field(
        default=None,
        description="""Free-text provenance (e.g. 'replicate SD, n=5',
        'calibration certificate', 'MCMC posterior
        SD').""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Uncertainty/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Uncertainty",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class UncertaintyComponent(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    name: str = Field(
        default=...,
        description="""Short key naming the error source ('calibration',
        'composition', 'purity', 'repeatability').
        The pair (name, correlationScope) is the
        correlation key: components sharing it
        on different dimensions of one dataset
        are the SAME source and fully correlated
        across those axes.""",
    )
    correlationScope: CorrelationScope = Field(
        default=...,
        description="""Across which values this component is fully
        correlated: POINT (independent per
        DataPoint — the noise floor), SERIES
        (shared within a series, independent
        between series), DATASET (shared by all
        series of the dataset, e.g. instrument
        calibration).""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Free-text provenance (certificate, statement in
        the source paper).""",
    )
    value: Optional[float] = Field(
        default=None,
        description="""Component magnitude as a standard uncertainty in
        the Dimension's unit. Exactly one of or is
        given. MUST be ≥ 0.""",
    )
    relativeValue: Optional[float] = Field(
        default=None,
        description="""Component magnitude as a dimensionless fraction of
        the measured value. MUST be ≥ 0.""",
    )
    type: Optional[UncertaintyType] = Field(
        default=None,
        description="""Optional; defaults to STANDARD_UNCERTAINTY.""",
    )
    evaluationType: Optional[EvaluationType] = Field(
        default=None,
        description="""GUM Type A / Type B provenance of this component
        (typically TYPE_B for calibration, TYPE_A
        for repeatability).""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:UncertaintyComponent/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:UncertaintyComponent",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class FittedModel(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    modelID: str = Field(
        default=...,
        description="""Document-unique identifier.""",
    )
    name: Optional[str] = Field(
        default=None,
        description="""Short machine-readable model name (e.g.
        'vft', 'litovitz', 'macedo_litovitz',
        'redlich_kister', 'exp_density').""",
    )
    modelEquation: Optional[str] = Field(
        default=None,
        description="""Human-readable equation defining what the
        parameters mean (e.g. 'ln(eta) = ln(A) +
        B / (T - T0)').""",
    )
    fittedQuantity: Optional[QuantityKind] = Field(
        default=None,
        description="""The property the model describes (e.g. VISCOSITY),
        linking the fit to the standard quantity
        vocabulary.""",
    )
    variable: list[ModelVariable] = Field(
        default_factory=list,
        description="""Binds each non-parameter symbol of to a state-
        space axis (dimensionID) or to a quantity
        + unit, so the equation is evaluable from
        the document alone — no external name
        registry is needed to know what 'T' or
        'eta' means, or in which unit.""",
    )
    operationType: Optional[OperationType] = Field(
        default=None,
        description="""How the parameters were obtained
        (e.g. LEAST_SQUARES_FIT,
        WEIGHTED_LEAST_SQUARES_FIT,
        BAYESIAN_INFERENCE).""",
    )
    parameter: list[FittedParameter] = Field(
        default_factory=list,
        description="""The derived parameters, in a fixed order. This
        order defines the row/column order of .""",
    )
    covariance: list[float] = Field(
        default_factory=list,
        description="""Optional parameter covariance matrix (posterior
        covariance for Bayesian fits, the
        estimated covariance of the estimator
        for regression), stored flattened in row-
        major order over the first k entries of ,
        so its length is exactly k². A fit may
        cover fewer parameters than are reported
        (k ≤ n); the covariance basis is always
        the leading k of . REQUIRED to correctly
        propagate correlated parameters — e.g.
        the VFT B–T0 or the E_a–V0 correlation —
        into predicted quantities. (Flat rather
        than nested because a matrix type is not
        expressible: md-models silently collapses
        to .)""",
    )
    appliesTo: list[Condition] = Field(
        default_factory=list,
        description="""Optional fixed conditions the fit is pinned to
        (e.g. the composition and pressure of
        the series it summarizes). Uses the same
        Condition form as a Series, so a fit's
        location in state space is expressed
        identically to a measurement's.""",
    )
    domain: Optional[Domain] = Field(
        default=None,
        description="""Optional validity range of the fit (e.g. the
        temperature interval). Predictions
        outside it are advisory-flagged, as for a
        Dimension domain.""",
    )
    sourceSeries: list[str] = Field(
        default_factory=list,
        description="""Optional seriesIDs whose points entered the fit,
        for traceability. MUST resolve.""",
    )
    sourceDatapoint: list[str] = Field(
        default_factory=list,
        description="""Optional datapointIDs used, when a fit is over
        a subset finer than whole series. MUST
        resolve.""",
    )
    parameterDefinition: list[KeyValue] = Field(
        default_factory=list,
        description="""Fit configuration and hyperparameters (priors,
        sampler settings, weighting scheme, fixed
        constants, non-default options), mirroring
        Derivation.parameter.""",
    )
    qualityMetric: list[KeyValue] = Field(
        default_factory=list,
        description="""Goodness-of-fit / inference diagnostics (RMSE,
        R², reduced χ², R-hat, ESS, LOO, WAIC,
        log-likelihood, …). Use for typed queries
        (e.g. R-hat < 1.01).""",
    )
    nPoints: Optional[int] = Field(
        default=None,
        description="""Optional number of measurement points used in
        the fit.""",
    )
    software: Optional[str] = Field(
        default=None,
        description="""Software used (e.g. 'NumPyro').""",
    )
    softwareVersion: Optional[str] = Field(
        default=None,
        description="""Version string.""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Free-text context.""",
    )
    externalReference: list[ExternalReference] = Field(
        default_factory=list,
        description="""Links to artifacts of this fit that are not
        expressible as parameters + covariance —
        above all full posterior draws (ArviZ /
        netCDF, type POSTERIOR_SAMPLES) for non-
        Gaussian posteriors such as the VFT B–T0
        correlation.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:FittedModel/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:FittedModel",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "modelID": {
                "@type": "@id",
            },
            "fittedQuantity": "qudt:hasQuantityKind",
            "sourceSeries": {
                "@type": "@id",
            },
            "sourceDatapoint": {
                "@type": "@id",
            },
        }
    )

    def filter_variable(self, **kwargs) -> list[ModelVariable]:
        """Filters the variable attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ModelVariable]: The filtered list of ModelVariable objects
        """

        return FilterWrapper[ModelVariable](self.variable, **kwargs).filter()

    def filter_parameter(self, **kwargs) -> list[FittedParameter]:
        """Filters the parameter attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[FittedParameter]: The filtered list of FittedParameter objects
        """

        return FilterWrapper[FittedParameter](self.parameter, **kwargs).filter()

    def filter_appliesTo(self, **kwargs) -> list[Condition]:
        """Filters the appliesTo attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[Condition]: The filtered list of Condition objects
        """

        return FilterWrapper[Condition](self.appliesTo, **kwargs).filter()

    def filter_parameterDefinition(self, **kwargs) -> list[KeyValue]:
        """Filters the parameterDefinition attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[KeyValue]: The filtered list of KeyValue objects
        """

        return FilterWrapper[KeyValue](self.parameterDefinition, **kwargs).filter()

    def filter_qualityMetric(self, **kwargs) -> list[KeyValue]:
        """Filters the qualityMetric attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[KeyValue]: The filtered list of KeyValue objects
        """

        return FilterWrapper[KeyValue](self.qualityMetric, **kwargs).filter()

    def filter_externalReference(self, **kwargs) -> list[ExternalReference]:
        """Filters the externalReference attribute based on the given kwargs

        Args:
            **kwargs: The attributes to filter by.

        Returns:
            list[ExternalReference]: The filtered list of ExternalReference objects
        """

        return FilterWrapper[ExternalReference](self.externalReference, **kwargs).filter()


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


    def add_to_variable(
        self,
        symbol: str,
        role: Optional[VariableRole]= None,
        dimensionID: Optional[str]= None,
        quantity: Optional[QuantityKind]= None,
        unit: Optional[UnitDefinition]= None,
        **kwargs,
    ):
        params = {
            "symbol": symbol,
            "role": role,
            "dimensionID": dimensionID,
            "quantity": quantity,
            "unit": unit
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.variable.append(
            ModelVariable(**params)
        )

        return self.variable[-1]


    def add_to_parameter(
        self,
        name: str,
        value: float,
        unit: Optional[UnitDefinition]= None,
        quantity: Optional[QuantityKind]= None,
        uncertainty: Optional[Uncertainty]= None,
        distribution: Optional[str]= None,
        appliesToSeries: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "name": name,
            "value": value,
            "unit": unit,
            "quantity": quantity,
            "uncertainty": uncertainty,
            "distribution": distribution,
            "appliesToSeries": appliesToSeries
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.parameter.append(
            FittedParameter(**params)
        )

        return self.parameter[-1]


    def add_to_appliesTo(
        self,
        conditionID: str,
        dimensionID: Optional[str]= None,
        quantity: Optional[QuantityKind]= None,
        value: Optional[float]= None,
        unit: Optional[UnitDefinition]= None,
        uncertainty: Optional[Uncertainty]= None,
        appliesTo: Optional[str]= None,
        phase: Optional[Phase]= None,
        constraint: Optional[StateConstraint]= None,
        composition: Optional[Composition]= None,
        **kwargs,
    ):
        params = {
            "conditionID": conditionID,
            "dimensionID": dimensionID,
            "quantity": quantity,
            "value": value,
            "unit": unit,
            "uncertainty": uncertainty,
            "appliesTo": appliesTo,
            "phase": phase,
            "constraint": constraint,
            "composition": composition
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.appliesTo.append(
            Condition(**params)
        )

        return self.appliesTo[-1]


    def add_to_parameterDefinition(
        self,
        name: Optional[str]= None,
        value: Optional[str]= None,
        numericValue: Optional[float]= None,
        unit: Optional[UnitDefinition]= None,
        **kwargs,
    ):
        params = {
            "name": name,
            "value": value,
            "numericValue": numericValue,
            "unit": unit
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.parameterDefinition.append(
            KeyValue(**params)
        )

        return self.parameterDefinition[-1]


    def add_to_qualityMetric(
        self,
        name: Optional[str]= None,
        value: Optional[str]= None,
        numericValue: Optional[float]= None,
        unit: Optional[UnitDefinition]= None,
        **kwargs,
    ):
        params = {
            "name": name,
            "value": value,
            "numericValue": numericValue,
            "unit": unit
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.qualityMetric.append(
            KeyValue(**params)
        )

        return self.qualityMetric[-1]


    def add_to_externalReference(
        self,
        referenceID: Optional[str]= None,
        type: Optional[ReferenceType]= None,
        identifier: Optional[str]= None,
        description: Optional[str]= None,
        **kwargs,
    ):
        params = {
            "referenceID": referenceID,
            "type": type,
            "identifier": identifier,
            "description": description
        }

        if "id" in kwargs:
            params["id"] = kwargs["id"]

        self.externalReference.append(
            ExternalReference(**params)
        )

        return self.externalReference[-1]

class ModelVariable(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    symbol: str = Field(
        default=...,
        description="""The symbol as it appears in (e.g. 'T', 'eta').""",
    )
    role: Optional[VariableRole] = Field(
        default=None,
        description="""Whether the symbol is an input (state variable /
        measurement parameter) or the model's
        output (the fitted property).""",
    )
    dimensionID: Optional[str] = Field(
        default=None,
        description="""Optional. Binds the symbol to an axis of the
        dataset's StateSpace — the strongest
        binding; the quantity follows from the
        Dimension, and so does the unit unless the
        unit field is set.""",
    )
    quantity: Optional[QuantityKind] = Field(
        default=None,
        description="""Optional. Quantity binding when no axis applies.""",
    )
    unit: Optional[UnitDefinition] = Field(
        default=None,
        description="""Optional. Unit the equation expects for this
        symbol (the parameters were fitted in it).
        It may differ from the bound Dimension's
        unit — a fit works in canonical units —
        and then a reader converts the axis values
        into it before evaluating. Writers set
        it for every dimensional symbol; REQUIRED
        when no dimensionID is set and the symbol
        is dimensional.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:ModelVariable/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:ModelVariable",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "dimensionID": {
                "@type": "@id",
            },
            "quantity": "qudt:hasQuantityKind",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class FittedParameter(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    name: str = Field(
        default=...,
        description="""Parameter name as used in (e.g. 'Ea', 'lnA', 'B',
        'T0', 'V0').""",
    )
    value: float = Field(
        default=...,
        description="""Best estimate — fitted coefficient, or posterior
        mean/median.""",
    )
    unit: Optional[UnitDefinition] = Field(
        default=None,
        description="""The unit of the parameter value.""",
    )
    quantity: Optional[QuantityKind] = Field(
        default=None,
        description="""Optional link to a standard quantity when the
        parameter is itself a physical property
        (e.g. an activation energy), so derived
        quantities stay discoverable through the
        vocabulary.""",
    )
    uncertainty: Optional[Uncertainty] = Field(
        default=None,
        description="""Optional GUM-aligned marginal uncertainty on
        this parameter (posterior SD or credible
        interval for Bayesian fits, standard error
        or confidence interval for regression).
        The joint correlation between parameters
        lives in FittedModel.covariance.""",
    )
    distribution: Optional[str] = Field(
        default=None,
        description="""Optional marginal distribution the estimate/
        interval refers to (e.g. 'normal',
        'lognormal', 'empirical_posterior'),
        giving meaning to an asymmetric interval.""",
    )
    appliesToSeries: Optional[str] = Field(
        default=None,
        description="""Optional. For hierarchical / partial-pooling fits:
        the Series this parameter instance belongs
        to (e.g. a per-series offset or a group-
        level deviation). MUST resolve when set.
        Replaces naming conventions for indexed
        parameters.""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:FittedParameter/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:FittedParameter",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantity": "qudt:hasQuantityKind",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
            "appliesToSeries": {
                "@type": "@id",
            },
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class Curation(BaseModel):

    model_config: ConfigDict = ConfigDict( # type: ignore
        validate_assignment = True,
    ) # type: ignore

    curator: Optional[str] = Field(
        default=None,
        description="""Person or agent responsible for the record (name,
        or a pipeline/service identifier).""",
    )
    curatorOrcid: Optional[str] = Field(
        default=None,
        description="""Optional ORCID iD of a human curator.""",
    )
    date: Optional[str] = Field(
        default=None,
        description="""Curation date (ISO 8601).""",
    )
    extractionMethod: Optional[ExtractionMethod] = Field(
        default=None,
        description="""How the record was produced (manual entry, LLM
        extraction, ThermoML import, programmatic,
        …).""",
    )
    tool: Optional[str] = Field(
        default=None,
        description="""Tool or pipeline used (e.g. 'FAIRFluids-extract',
        'MinerU', an LLM model name).""",
    )
    toolVersion: Optional[str] = Field(
        default=None,
        description="""Version of the tool / pipeline / model.""",
    )
    sourceHash: Optional[str] = Field(
        default=None,
        description="""Optional content hash of the source artifact (PDF,
        XML) the record was extracted from, for
        reproducibility and audit.""",
    )
    reviewStatus: Optional[ReviewStatus] = Field(
        default=None,
        description="""Human/automated review state of the record.""",
    )
    confidence: Optional[float] = Field(
        default=None,
        description="""Optional extractor confidence in (0, 1).
        Meaningful for LLM-extracted records;
        enables triage of what needs human review.""",
    )
    description: Optional[str] = Field(
        default=None,
        description="""Free-text curation note (e.g. which tables
        were merged, known ambiguities left for
        review).""",
    )

    # JSON-LD fields
    ld_id: str = Field(
        serialization_alias="@id",
        default_factory=lambda: "fairfluids:Curation/" + str(uuid4())
    )
    ld_type: list[str] = Field(
        serialization_alias="@type",
        default_factory = lambda: [
            "fairfluids:Curation",
        ],
    )
    ld_context: dict[str, str | dict] = Field(
        serialization_alias="@context",
        default_factory = lambda: {
            "fairfluids": "https://github.com/FAIRChemistry/FAIRFluids/",
            "prov": "http://www.w3.org/ns/prov#",
            "quantitykind": "http://qudt.org/vocab/quantitykind/",
            "qudt": "http://qudt.org/schema/qudt/",
            "schema": "https://schema.org/",
            "unit": "http://qudt.org/vocab/unit/",
        }
    )


    def set_attr_term(
        self,
        attr: str,
        term: str | dict,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Sets the term for a given attribute in the JSON-LD object

        Example:
            # Using an IRI term
            >> obj.set_attr_term("name", "http://schema.org/givenName")

            # Using a prefix and term
            >> obj.set_attr_term("name", "schema:givenName", "schema", "http://schema.org")

            # Usinng a dictionary term
            >> obj.set_attr_term("name", {"@id": "http://schema.org/givenName", "@type": "@id"})

        Args:
            attr (str): The attribute to set the term for
            term (str | dict): The term to set for the attribute

        Raises:
            AssertionError: If the attribute is not found in the model
        """

        assert attr in self.model_fields, f"Attribute {attr} not found in {self.__class__.__name__}"

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_context[attr] = term

    def add_type_term(
        self,
        term: str,
        prefix: str | None = None,
        iri: str | None = None
    ):
        """Adds a term to the @type field of the JSON-LD object

        Example:
            # Using a term
            >> obj.add_type_term("https://schema.org/Person")

            # Using a prefixed term
            >> obj.add_type_term("schema:Person", "schema", "https://schema.org/Person")

        Args:
            term (str): The term to add to the @type field
            prefix (str, optional): The prefix to use for the term. Defaults to None.
            iri (str, optional): The IRI to use for the term prefix. Defaults to None.

        Raises:
            ValueError: If prefix is provided but iri is not
            ValueError: If iri is provided but prefix is not
        """

        if prefix:
            validate_prefix(term, prefix)

        add_namespace(self, prefix, iri)
        self.ld_type.append(term)


class LitType(Enum):
    BOOK = "book"
    CONFERENCE_PROCEEDINGS = "conferenceProceedings"
    JOURNAL = "journal"
    PATENT = "patent"
    PERSONAL_CORRESPONDENCE = "personalCorrespondence"
    REPORT = "report"
    THESIS = "thesis"
    UNSPECIFIED = "unspecified"

class ComponentRole(Enum):
    COSOLVENT = "cosolvent"
    DISPERSED_PHASE = "dispersed_phase"
    ELECTROLYTE = "electrolyte"
    HBA = "hba"
    HBD = "hbd"
    ION = "ion"
    SOLUTE = "solute"
    SOLVENT_MAJOR = "solvent_major"
    SOLVENT_MINOR = "solvent_minor"
    UNSPECIFIED = "unspecified"

class LotSource(Enum):
    COMMERCIAL = "commercial"
    NATURAL_PRODUCT = "natural_product"
    NO_SAMPLE = "no_sample"
    NOT_STATED = "not_stated"
    REFERENCE_MATERIAL = "reference_material"
    SYNTHESIZED_BY_AUTHORS = "synthesized_by_authors"
    SYNTHESIZED_BY_OTHERS = "synthesized_by_others"

class LotStatus(Enum):
    NO_SAMPLE = "no_sample"
    NOT_DESCRIBED = "not_described"
    PREVIOUS_PAPER = "previous_paper"
    UNKNOWN = "unknown"

class Phase(Enum):
    BIPHASIC_LIQUID = "biphasic_liquid"
    CRYSTALLIZED = "crystallized"
    DECOMPOSED = "decomposed"
    EMULSION = "emulsion"
    GAS = "gas"
    GEL = "gel"
    GLASSY = "glassy"
    LIQUID = "liquid"
    PRECIPITATED = "precipitated"
    SOLID = "solid"
    SUPERCRITICAL = "supercritical"
    SUSPENSION = "suspension"
    UNSPECIFIED = "unspecified"
    UNSTABLE = "unstable"

class CompositionType(Enum):
    MASS_FRACTION = "mass_fraction"
    MOLE_FRACTION = "mole_fraction"
    VOLUME_FRACTION = "volume_fraction"

class CompositionClosure(Enum):
    COMPLETE = "complete"
    MULTI_SOLVENT_MOLALITY = "multi_solvent_molality"
    NEEDS_DENSITY = "needs_density"
    UNDER_DETERMINED = "under_determined"

class WaterBasis(Enum):
    NOMINAL = "nominal"
    WATER_INCLUDED = "water_included"

class StateConstraint(Enum):
    SATURATION = "saturation"

class MethodType(Enum):
    CORRELATION = "correlation"
    EXPERIMENTAL = "experimental"
    LITERATURE = "literature"
    PREDICTION = "prediction"
    SIMULATION = "simulation"

class OperationType(Enum):
    AVERAGING = "averaging"
    BAYESIAN_INFERENCE = "bayesian_inference"
    EXTRAPOLATION = "extrapolation"
    INTERPOLATION = "interpolation"
    LEAST_SQUARES_FIT = "least_squares_fit"
    ML_PREDICTION = "ml_prediction"
    NONLINEAR_REGRESSION = "nonlinear_regression"
    OTHER = "other"
    REPLICATE_AGGREGATION = "replicate_aggregation"
    UNIT_CONVERSION = "unit_conversion"
    WEIGHTED_LEAST_SQUARES_FIT = "weighted_least_squares_fit"

class ReferenceType(Enum):
    CHEBI = "chebi"
    DOI = "doi"
    ENZYMEML = "enzymeml"
    MODEL_REPOSITORY = "model_repository"
    OTHER = "other"
    PHASE_EQUILIBRIUM = "phase_equilibrium"
    POSTERIOR_SAMPLES = "posterior_samples"
    PUBCHEM = "pubchem"
    RHEA = "rhea"
    SPECTRAL = "spectral"
    STRENDA = "strenda"
    UNIPROT = "uniprot"
    URL = "url"
    XDL = "xdl"

class UncertaintyType(Enum):
    COMBINED_STANDARD_UNCERTAINTY = "combined_standard_uncertainty"
    CONFIDENCE_INTERVAL = "confidence_interval"
    CREDIBLE_INTERVAL = "credible_interval"
    EXPANDED_UNCERTAINTY = "expanded_uncertainty"
    FIT_RESIDUAL = "fit_residual"
    STANDARD_DEVIATION = "standard_deviation"
    STANDARD_UNCERTAINTY = "standard_uncertainty"

class EvaluationType(Enum):
    MIXED = "mixed"
    NOT_SPECIFIED = "not_specified"
    TYPE_A = "type_a"
    TYPE_B = "type_b"

class CorrelationScope(Enum):
    DATASET = "dataset"
    POINT = "point"
    SERIES = "series"

class VariableRole(Enum):
    INPUT = "input"
    OUTPUT = "output"

class LimitType(Enum):
    EXACT = "exact"
    LOWER_BOUND = "lower_bound"
    UPPER_BOUND = "upper_bound"

class ExtractionMethod(Enum):
    LLM_EXTRACTED = "llm_extracted"
    MANUAL = "manual"
    OTHER = "other"
    PROGRAMMATIC = "programmatic"
    THERMOML_IMPORT = "thermoml_import"

class ReviewStatus(Enum):
    AUTO_VALIDATED = "auto_validated"
    HUMAN_REVIEWED = "human_reviewed"
    PUBLISHED = "published"
    UNREVIEWED = "unreviewed"

class QuantityKind(Enum):
    ACTIVITY = "activity"
    ACTIVITY_COEFFICIENT = "activity_coefficient"
    AMOUNT_DENSITY = "amount_density"
    AMOUNT_RATIO_SOLUTE_SOLVENT = "amount_ratio_solute_solvent"
    APPARENT_MOLAR_ENTHALPY = "apparent_molar_enthalpy"
    APPARENT_MOLAR_HEAT_CAPACITY = "apparent_molar_heat_capacity"
    APPARENT_MOLAR_VOLUME = "apparent_molar_volume"
    BOILING_POINT = "boiling_point"
    COMPRESSIBILITY_FACTOR = "compressibility_factor"
    DENSITY = "density"
    DIFFUSION_COEFFICIENT = "diffusion_coefficient"
    ELECTRICAL_CONDUCTIVITY = "electrical_conductivity"
    EQUILIBRIUM_CONSTANT_MOLE_FRACTION = "equilibrium_constant_mole_fraction"
    EQUILIBRIUM_CONSTANT_PARTIAL_PRESSURE = "equilibrium_constant_partial_pressure"
    ET30 = "et30"
    EUTECTIC_TEMPERATURE = "eutectic_temperature"
    EXCESS_MOLAR_ENTHALPY = "excess_molar_enthalpy"
    EXCESS_MOLAR_GIBBS_ENERGY = "excess_molar_gibbs_energy"
    EXCESS_MOLAR_HEAT_CAPACITY = "excess_molar_heat_capacity"
    EXCESS_MOLAR_VOLUME = "excess_molar_volume"
    FREQUENCY = "frequency"
    FUGACITY_COEFFICIENT = "fugacity_coefficient"
    GLASS_TRANSITION_TEMPERATURE = "glass_transition_temperature"
    HENRY_CONSTANT_CONCENTRATION = "henry_constant_concentration"
    HENRY_CONSTANT_MOLALITY = "henry_constant_molality"
    HENRY_CONSTANT_MOLE_FRACTION = "henry_constant_mole_fraction"
    INTERFACIAL_TENSION = "interfacial_tension"
    ISOBARIC_EXPANSION_COEFFICIENT = "isobaric_expansion_coefficient"
    ISOTHERMAL_COMPRESSIBILITY = "isothermal_compressibility"
    JOULE_THOMSON_COEFFICIENT = "joule_thomson_coefficient"
    KAMLET_TAFT_ALPHA = "kamlet_taft_alpha"
    KAMLET_TAFT_BETA = "kamlet_taft_beta"
    KAMLET_TAFT_PI_STAR = "kamlet_taft_pi_star"
    KINEMATIC_VISCOSITY = "kinematic_viscosity"
    MASS_CONCENTRATION = "mass_concentration"
    MASS_FRACTION = "mass_fraction"
    MASS_RATIO_SOLUTE_SOLVENT = "mass_ratio_solute_solvent"
    MELTING_POINT = "melting_point"
    MOLALITY = "molality"
    MOLAR_CONCENTRATION = "molar_concentration"
    MOLAR_CONDUCTIVITY = "molar_conductivity"
    MOLAR_ENTHALPY = "molar_enthalpy"
    MOLAR_ENTHALPY_FUNCTION = "molar_enthalpy_function"
    MOLAR_ENTHALPY_OF_DILUTION = "molar_enthalpy_of_dilution"
    MOLAR_ENTHALPY_OF_MIXING = "molar_enthalpy_of_mixing"
    MOLAR_ENTHALPY_OF_REACTION = "molar_enthalpy_of_reaction"
    MOLAR_ENTHALPY_OF_SOLUTION = "molar_enthalpy_of_solution"
    MOLAR_ENTHALPY_OF_TRANSITION = "molar_enthalpy_of_transition"
    MOLAR_ENTHALPY_OF_VAPORIZATION = "molar_enthalpy_of_vaporization"
    MOLAR_ENTROPY = "molar_entropy"
    MOLAR_ENTROPY_OF_REACTION = "molar_entropy_of_reaction"
    MOLAR_GIBBS_ENERGY = "molar_gibbs_energy"
    MOLAR_GIBBS_ENERGY_OF_REACTION = "molar_gibbs_energy_of_reaction"
    MOLAR_HEAT_CAPACITY = "molar_heat_capacity"
    MOLAR_INTERNAL_ENERGY_OF_REACTION = "molar_internal_energy_of_reaction"
    MOLAR_VOLUME = "molar_volume"
    MOLARITY = "molarity"
    MOLE_FRACTION = "mole_fraction"
    NILE_RED_POLARITY = "nile_red_polarity"
    OSMOTIC_COEFFICIENT = "osmotic_coefficient"
    OSTWALD_COEFFICIENT = "ostwald_coefficient"
    PARTIAL_MOLAR_ENTHALPY = "partial_molar_enthalpy"
    PARTIAL_MOLAR_VOLUME = "partial_molar_volume"
    PARTIAL_PRESSURE = "partial_pressure"
    PH = "ph"
    PRESSURE = "pressure"
    REFRACTIVE_INDEX = "refractive_index"
    RELATIVE_PERMITTIVITY = "relative_permittivity"
    SECOND_VIRIAL_COEFFICIENT = "second_virial_coefficient"
    SELF_DIFFUSION_COEFFICIENT = "self_diffusion_coefficient"
    SHEAR_RATE = "shear_rate"
    SOLUTE_AMOUNT_PER_SOLUTION_MASS = "solute_amount_per_solution_mass"
    SPECIFIC_HEAT_CAPACITY = "specific_heat_capacity"
    SPECIFIC_INTERNAL_ENERGY_OF_REACTION = "specific_internal_energy_of_reaction"
    SPECIFIC_VOLUME = "specific_volume"
    SPEED_OF_SOUND = "speed_of_sound"
    SURFACE_TENSION = "surface_tension"
    TEMPERATURE = "temperature"
    THERMAL_CONDUCTIVITY = "thermal_conductivity"
    THERMAL_DIFFUSIVITY = "thermal_diffusivity"
    THERMAL_PRESSURE_COEFFICIENT = "thermal_pressure_coefficient"
    THERMODYNAMIC_EQUILIBRIUM_CONSTANT = "thermodynamic_equilibrium_constant"
    THIRD_VIRIAL_COEFFICIENT = "third_virial_coefficient"
    VAPOR_PRESSURE = "vapor_pressure"
    VISCOSITY = "viscosity"
    VOLUME_FRACTION = "volume_fraction"
    VOLUMETRIC_HEAT_CAPACITY = "volumetric_heat_capacity"
    WATER_ACTIVITY = "water_activity"
    WATER_CONTENT_MASS = "water_content_mass"
    WATER_CONTENT_MOLE = "water_content_mole"
    WAVELENGTH = "wavelength"

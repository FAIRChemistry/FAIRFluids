# FAIRFluids Neo4j Adapter

Deterministic FAIRFluids 3.1–3.3 to Neo4j Labeled Property Graph projection.
The adapter contains no LLM calls and accepts both generated Pydantic objects and
raw JSON/YAML documents.

## Install and start Neo4j

```bash
./install.sh
```

The script creates `.env`, installs the Python package, starts
`neo4j:5-community`, waits for the Bolt health check, and initializes the schema.
It is safe to run repeatedly.

To delete all local graph data and recreate the service:

```bash
./install.sh --reset
```

## CLI

```bash
fairfluids-neo4j init-schema
fairfluids-neo4j load document.json
fairfluids-neo4j load document.yaml --batch-size 500
fairfluids-neo4j load-thermoml /path/to/thermoml-xml --report batch-report.json
./scripts/load_thermoml_dir.sh /path/to/thermoml-xml
```

`load-thermoml` recursively loads all `.xml` files via `ingest.thermoml.from_thermoml`.
For a smoke test on the first files only:

```bash
./scripts/load_thermoml_dir.sh --limit 10 /home/sga/Schreibtisch/xml
```

The wrapper installs FAIRFluids into the Neo4j venv on first run if needed
(`pip install -e ..` from the FF2 repository root).

Connection settings come from `.env` or the process environment.


## Python input

```python
from fairfluids.core.lib import FAIRFluidsDocument
from fairfluids_neo4j import GraphQuery, Neo4jConfig, Neo4jLoader

document = FAIRFluidsDocument(...)
with Neo4jLoader(Neo4jConfig.from_env()) as loader:
    summary = loader.load(document, include_unreviewed=True)

with GraphQuery(Neo4jConfig.from_env()) as q:
    table = q.property_table("viscosity", against="temperature")
```

The main CLI is the same path:

```bash
fairfluids graph load document.json --include-unreviewed
fairfluids graph load --dir corpus/ --include-unreviewed
```

By default only documents whose ``reviewStatus`` is ``auto_validated`` or
above are loaded. ThermoML and CSV ingest write ``unreviewed``, so the flag
is required for those files.

Re-loading a document deletes its owned subgraph first, then writes again.
Shared ``Compound``, ``System`` and ``FluidIdentity`` nodes are reused.

The same loader accepts a path, raw mapping, or the internal `DocumentIR`.

## Canonical values

Each `StateValue` and `PropValue` carries canonical `value` and `ucum`
properties, plus `originalValue` and `originalUcum`. UCUM conversion is handled
by `ucumvert`, with a small maintained fallback for the contract's common units.
Conversions that need state, such as molarity to molality, fail unless the same
data point provides density and the component provides molecular weight. A
composition that cannot become mole fractions that way keeps its coordinate as
a raw `StateValue` in its own quantity, and the loss is reported (see below).

Pressure is stored in `kPa`, an SI-prefixed UCUM unit, to preserve the worked
retrieval contract where one bar is queried as approximately `100`.

## Neo4j Community constraint note

Neo4j Community does not support `NODE KEY`. The adapter therefore uses
composite `UNIQUE` constraints for method and data-point identity, while
Pydantic validation requires all key properties before a write. This preserves
the required uniqueness and remains runnable on the requested Community image.

## Batch loads

```bash
python -m fairfluids_neo4j.thermoml_batch CORPUS_DIR --include-unreviewed \
    --journal run.jsonl --report run.json
# after a crash or reboot: the same command plus --resume
```

`--journal` appends one durable JSON line per file as it finishes — with the
series/datasets the ingest dropped and the columns/compositions the projection
could not store — so an interrupted run loses at most the file in flight.
`--resume` skips files the journal records as loaded by the current projection
version.

## Tests

```bash
pytest -m "not integration"                       # pure projection, no database
docker compose --profile test up -d neo4j-test    # throwaway instance, tmpfs
FAIRFLUIDS_NEO4J_TEST_URI=bolt://127.0.0.1:17687 pytest -m integration
```

The integration tests never use `.env` (the corpus instance). They need
`FAIRFLUIDS_NEO4J_TEST_URI`, skip without it, and refuse to run against a
database that holds documents they did not create.

## Neo4j Browser troubleshooting

### OIDC/OAuth console messages

Messages such as `No SSO providers found` or
`SSO provider discovery attempt failed on endpoint: http://localhost:7687` are
normal for Neo4j Community Edition. The browser probes HTTP and Bolt ports for
SSO, finds none, and continues. They are not adapter errors.

Connect with:

- Browser URL: `http://localhost:7474`
- Connection URI: `neo4j://localhost:7687`
- Username: `neo4j`
- Password: value after `/` in `NEO4J_AUTH` from `.env`

If the browser saved an old password, disconnect and reconnect with the current
`.env` credentials.

### Authentication failures after a failed install

If `./install.sh` previously failed mid-startup, the `./data` directory may
contain a database initialized with a different password than the current
`NEO4J_AUTH`. Reset cleanly:

```bash
./install.sh --reset
```


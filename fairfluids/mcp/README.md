# FAIRFluids ThermoML MCP server

An [MCP](https://modelcontextprotocol.io) server that exposes the FAIRFluids
ThermoML pipeline — **search → download → FAIRFluids conversion → filter →
visualization** — as tools an LLM client (e.g. Claude Desktop) can drive from
natural language. No programming required by the end user.

## Install

The server ships as the optional `mcp` extra:

```bash
uv sync --extra mcp        # or: pip install -e ".[mcp]"
```

Run it (stdio transport):

```bash
python -m fairfluids.mcp
```

## Claude Desktop configuration

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "fairfluids-thermoml": {
      "command": "/absolute/path/to/FAIRFluids/.venv/bin/python",
      "args": ["-m", "fairfluids.mcp"],
      "env": {
        "FAIRFLUIDS_MCP_WORKSPACE": "/absolute/path/to/a/working/folder"
      }
    }
  }
}
```

`FAIRFLUIDS_MCP_WORKSPACE` sets where downloads, converted documents and plots
are written. If unset, a `fairfluids_mcp_workspace/` folder is created in the
current directory.

## Workflow & tools

The tools share state through the workspace, so datasets are referenced by
their ThermoML **DOI** (or the shorthand `"all"`). A typical session:

| Step | Tool | What it does |
|------|------|--------------|
| 1 | `search_thermoml` | Lucene search over the NIST ThermoML archive, then **local filtering** by mixture size, measured properties, and temperature/pressure windows. Caches the hits. |
| 2 | `list_results` | Re-show the cached search summaries. |
| 3 | `download_thermoml` | Download ThermoML XML for chosen DOIs (or `"all"`). |
| 4 | `convert_to_fairfluids` | Convert downloaded XML into FAIRFluids JSON (optionally PubChem-enriched). |
| 5 | `discover_plot_options` | List valid axes, properties and mole-fraction columns. |
| 6 | `filter_measurements` | Flat measurement records filtered by composition and property. |
| 7 | `plot_measurements` | Render a scatter/line PNG into the workspace. |
| — | `workspace_status` | Inventory of the workspace. |

### Filtering (`search_thermoml`)

Mirrors the filtering used in the FAIRFluids scripts:

- `mixture_type`: `pure` / `binary` / `ternary` / `custom` (+ `custom_component_count`)
- `property_names` + `require_properties`: e.g. only datasets that measure viscosity
- `mode`: `lenient` (a matching sub-dataset is enough) or `strict` (whole entry)
- `target_temperature_k` / `target_pressure_kpa` with tolerances
- `resolve_via_pubchem`: resolve component InChIKeys for precise component matching

### Example prompt

> Search ThermoML for binary mixtures of choline chloride and ethylene glycol
> that measured viscosity, download them, convert to FAIRFluids, and plot
> density vs temperature.

## Notes

- The filter/plot tools read the current FAIRFluids schema directly
  (`fluid.sample.measurement[]` with `propertyValue`/`parameterValue`); they do
  **not** depend on the older `fairfluids.visualization.core_plots` helpers,
  which target a previous schema layout.
- Search, download, conversion (PubChem) and resolution all make network
  requests to NIST and PubChem.

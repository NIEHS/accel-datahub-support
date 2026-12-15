# accel-datahub

Python package for supporting Accel DataHub evaluation.

## Installation

Install the package from a checkout with:

```bash
python -m pip install .
```

The package is imported as `accel_datahub`.

## Convert HEW Measures to a DataHub glossary

Install the package, then pass the measures YAML file to the converter. The
glossary is written to standard output by default; use `--output` to save it:

```bash
accel-datahub-glossary /path/to/HewMeasures.yaml --output glossary.yml
```

The converter maps the measure taxonomy to nested glossary nodes and places
each measure under its `taxonomy_parent`.

## Load a glossary into DataHub

The package can ingest an existing DataHub business-glossary YAML file:

```bash
accel-datahub-load-glossary glossary.yml
```

You can also pass a directory to load every `.yml` and `.yaml` file in it
(non-recursively, in filename order):

```bash
accel-datahub-load-glossary /path/to/glossaries/
```

By default, the loader connects to `http://localhost:8080`. Set
`DATAHUB_GMS_URL` to override the endpoint and `DATAHUB_GMS_TOKEN` to provide an
access token. Constructor properties are also available through
`accel_datahub.config.DataHubConfig`; environment variables take precedence
over those properties. Optional TLS settings are `DATAHUB_CA_CERTIFICATE_PATH`,
`DATAHUB_CLIENT_CERTIFICATE_PATH`, `DATAHUB_CLIENT_KEY_PATH`, and
`DATAHUB_DISABLE_SSL_VERIFICATION`. Client certificate and key paths must be
provided together.

```python
from accel_datahub.config import DataHubConfig
from accel_datahub.loader import load_glossary

config = DataHubConfig(server="https://datahub.example.com/gms", token="...")
load_glossary("glossary.yml", config)
```

## Load HEW LinkML entities into DataHub

Convert the full LinkML schema and all YAML modules in its `modules/` directory
into DataHub domains, entity datasets, and entity properties. Pass either the
entry schema or the modules directory:

```bash
accel-datahub-linkml-entities /path/to/hew-model/schema/hew.yaml
accel-datahub-linkml-entities /path/to/hew-model/schema/modules/
```

LinkML modules become DataHub domains. LinkML classes become DataHub entity
datasets, and class-owned or inherited slots become dataset schema properties.
Each LinkML enum becomes a glossary node with its permissible values as terms;
enum-valued schema properties are associated with those terms.
Use `--output` to write the DataHub metadata proposals as JSON Lines without
sending them to DataHub:

```bash
accel-datahub-linkml-entities hew.yaml --output hew-datahub-mcp.jsonl
```

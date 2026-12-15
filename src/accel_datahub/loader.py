"""Load DataHub business glossaries from YAML files."""

from __future__ import annotations

import argparse
from pathlib import Path

from accel_datahub.config import DataHubConfig


def load_glossary(
    glossary_path: str | Path, config: DataHubConfig | None = None
) -> None:
    """Ingest a DataHub business-glossary YAML file into DataHub."""
    from datahub.ingestion.run.pipeline import Pipeline

    datahub_config = config or DataHubConfig.from_env()
    pipeline = Pipeline.create(
        {
            "source": {
                "type": "datahub-business-glossary",
                "config": {"file": str(glossary_path)},
            },
            "sink": {
                "type": "datahub-rest",
                "config": datahub_config.to_sink_config(),
            },
        }
    )
    pipeline.run()
    pipeline.raise_from_status()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Load a DataHub business-glossary YAML file into DataHub."
    )
    parser.add_argument("glossary", type=Path, help="Path to the glossary YAML file")
    parser.add_argument(
        "--server",
        help="DataHub GMS URL (overridden by DATAHUB_GMS_URL when set)",
    )
    args = parser.parse_args()
    config = DataHubConfig(server=args.server or "http://localhost:8080")
    load_glossary(args.glossary, config)


if __name__ == "__main__":
    main()

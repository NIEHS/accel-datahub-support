"""Load DataHub business glossaries from YAML files."""

from __future__ import annotations

import argparse
from pathlib import Path

from accel_datahub.config import DataHubConfig


def load_glossary(
    glossary_path: str | Path, config: DataHubConfig | None = None
) -> None:
    """Ingest one glossary YAML file or all YAML files in a directory."""
    path = Path(glossary_path)
    if path.is_file():
        glossary_paths = [path]
    elif path.is_dir():
        glossary_paths = sorted(
            file
            for file in path.iterdir()
            if file.is_file() and file.suffix.lower() in {".yaml", ".yml"}
        )
        if not glossary_paths:
            raise ValueError(f"No YAML files found in directory: {path}")
    else:
        raise FileNotFoundError(f"Glossary path does not exist: {path}")

    from datahub.ingestion.run.pipeline import Pipeline

    datahub_config = config or DataHubConfig.from_env()
    for glossary_file in glossary_paths:
        pipeline = Pipeline.create(
            {
                "source": {
                    "type": "datahub-business-glossary",
                    "config": {"file": str(glossary_file)},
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
        description="Load DataHub business-glossary YAML file(s) into DataHub."
    )
    parser.add_argument(
        "glossary",
        type=Path,
        help="Path to a glossary YAML file or a directory containing YAML files",
    )
    parser.add_argument(
        "--server",
        help="DataHub GMS URL (overridden by DATAHUB_GMS_URL when set)",
    )
    args = parser.parse_args()
    config = DataHubConfig(server=args.server or "http://localhost:8080")
    load_glossary(args.glossary, config)


if __name__ == "__main__":
    main()

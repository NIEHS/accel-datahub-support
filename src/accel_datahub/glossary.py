"""Convert HEW Measures YAML vocabularies to DataHub business glossaries."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any


def _class_label(class_name: str, definition: dict[str, Any]) -> str:
    description = definition.get("description", "")
    if isinstance(description, str):
        if ":" in description:
            return description.split(":", 1)[1].strip()
        prefix = "Root domain for "
        if description.startswith(prefix):
            return description.removeprefix(prefix).strip()
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", class_name)


def measures_to_glossary(source: dict[str, Any]) -> dict[str, Any]:
    """Convert a loaded HEW Measures schema to DataHub glossary YAML data."""
    classes = source.get("classes")
    if not isinstance(classes, dict):
        raise ValueError("Input must contain a 'classes' mapping")

    enums = source.get("enums")
    if not isinstance(enums, dict) or not isinstance(
        enums.get("HEWMeasuresTerm"), dict
    ):
        raise ValueError("Input must contain the 'HEWMeasuresTerm' enum")
    permissible_values = enums["HEWMeasuresTerm"].get("permissible_values")
    if not isinstance(permissible_values, dict):
        raise ValueError("'HEWMeasuresTerm' must contain 'permissible_values'")

    nodes: dict[str, dict[str, Any]] = {}
    parent_classes: dict[str, str | None] = {}
    for class_name, definition in classes.items():
        if not isinstance(definition, dict):
            raise ValueError(f"Class {class_name!r} must be a mapping")
        parent = definition.get("is_a")
        if parent is not None and parent not in classes:
            raise ValueError(
                f"Class {class_name!r} has unknown parent class {parent!r}"
            )
        parent_classes[class_name] = parent
        if not definition.get("abstract", False):
            nodes[class_name] = {
                "name": _class_label(class_name, definition),
                "description": definition.get("description", ""),
                "terms": [],
                "nodes": [],
            }

    roots: list[dict[str, Any]] = []
    for class_name, node in nodes.items():
        parent = parent_classes[class_name]
        while parent is not None and parent not in nodes:
            parent = parent_classes[parent]
        if parent is None:
            roots.append(node)
        else:
            nodes[parent]["nodes"].append(node)

    for term_id, term in permissible_values.items():
        if not isinstance(term, dict):
            raise ValueError(f"Term {term_id!r} must be a mapping")
        title = term.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"Term {term_id!r} is missing a non-empty title")
        annotations = term.get("annotations", {})
        parent = (
            annotations.get("taxonomy_parent")
            if isinstance(annotations, dict)
            else None
        )
        if parent not in nodes:
            raise ValueError(
                f"Term {term_id!r} has unknown taxonomy_parent {parent!r}"
            )
        nodes[parent]["terms"].append(
            {
                "name": title,
                "description": term.get("description") or title,
            }
        )

    return {
        "version": "1",
        "source": "DataHub",
        "owners": {"users": ["datahub"]},
        "nodes": roots,
    }


def convert_file(input_path: Path, output_path: Path | None = None) -> None:
    """Convert an HEW Measures YAML file and write a DataHub glossary YAML file."""
    import yaml

    with input_path.open(encoding="utf-8") as source_file:
        source = yaml.safe_load(source_file)
    if not isinstance(source, dict):
        raise ValueError("Input YAML must contain a mapping at its root")

    glossary = measures_to_glossary(source)
    rendered = yaml.safe_dump(glossary, sort_keys=False, allow_unicode=True)
    if output_path is None:
        sys.stdout.write(rendered)
    else:
        output_path.write_text(rendered, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert HEW Measures YAML to a DataHub glossary YAML file."
    )
    parser.add_argument("input", type=Path, help="Path to HewMeasures.yaml")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Output glossary YAML path (defaults to standard output)",
    )
    args = parser.parse_args()
    convert_file(args.input, args.output)


if __name__ == "__main__":
    main()

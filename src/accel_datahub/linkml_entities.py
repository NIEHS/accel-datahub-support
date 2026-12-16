"""Convert LinkML YAML schemas into DataHub domains and entity properties."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

from accel_datahub.config import DataHubConfig

_RESOURCE_DOMAIN_NAMES = {
    "literature": "Publication",
    "survey_instrument": "Survey",
    "survey_dataset": "Survey",
    "geospatial_dataset": "Geospatial Data Set",
    "cohort": "Cohort",
    "software_code_library": "Software",
    "model": "Model",
    "tool": "Tool",
    "resource_collection": "Resource Collection",
}


def _slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", value.strip()).strip("-").lower()
    return slug or "unnamed"


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    return ""


def _resolve_import(base_dir: Path, import_name: str) -> Path | None:
    if ":" in import_name:
        return None
    candidates = [
        base_dir / f"{import_name}.yaml",
        base_dir / f"{import_name}.yml",
        base_dir / import_name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def load_linkml_schema(entry_path: Path) -> dict[str, Any]:
    """Load a LinkML entry point or schema directory and all its module YAML files."""
    entry_path = entry_path.resolve()
    module_dir: Path | None = None
    entry_file: Path | None = None

    if entry_path.is_dir():
        if (entry_path / "hew.yaml").is_file():
            entry_file = entry_path / "hew.yaml"
            module_dir = entry_path / "modules"
        elif (
            entry_path.name == "modules"
            and (entry_path.parent / "hew.yaml").is_file()
        ):
            entry_file = entry_path.parent / "hew.yaml"
            module_dir = entry_path
        else:
            module_dir = entry_path
    elif entry_path.is_file():
        if entry_path.name == "hew.yaml":
            entry_file = entry_path
            module_dir = entry_path.parent / "modules"
        elif entry_path.parent.name == "modules":
            root_schema = entry_path.parent.parent / "hew.yaml"
            if root_schema.is_file():
                entry_file = root_schema
                module_dir = entry_path.parent
            else:
                module_dir = entry_path.parent
        else:
            entry_file = entry_path
    else:
        raise FileNotFoundError(f"LinkML schema path does not exist: {entry_path}")

    loaded: dict[Path, dict[str, Any]] = {}

    def visit(path: Path) -> dict[str, Any]:
        path = path.resolve()
        if path in loaded:
            return loaded[path]
        with path.open(encoding="utf-8") as source_file:
            document = yaml.safe_load(source_file)
        if not isinstance(document, dict):
            raise ValueError(f"LinkML YAML must contain a mapping: {path}")
        loaded[path] = document

        imports = document.get("imports", [])
        if not isinstance(imports, list):
            raise ValueError(f"'imports' must be a list in {path}")
        for import_name in imports:
            if not isinstance(import_name, str):
                raise ValueError(f"Import name must be a string in {path}")
            imported_path = _resolve_import(path.parent, import_name)
            if imported_path is not None:
                visit(imported_path)
        return document

    if entry_file is not None:
        visit(entry_file)
    if module_dir is not None and module_dir.is_dir():
        module_files = sorted(
            path
            for pattern in ("*.yaml", "*.yml")
            for path in module_dir.rglob(pattern)
        )
        for module_file in module_files:
            visit(module_file)
    if not loaded:
        raise ValueError(f"No LinkML YAML files found at {entry_path}")

    merged: dict[str, Any] = {
        "id": "",
        "name": "",
        "title": "",
        "description": "",
        "version": "",
        "classes": {},
        "slots": {},
        "types": {},
        "enums": {},
    }
    for path, document in loaded.items():
        for key in ("classes", "slots", "types", "enums"):
            target = document.get(key)
            if target is not None:
                if not isinstance(target, dict):
                    raise ValueError(f"'{key}' must be a mapping in {path}")
                merged[key].update(target)
    metadata_path = entry_file or next(iter(loaded))
    for key in ("id", "name", "title", "description", "version"):
        if key in loaded[metadata_path]:
            merged[key] = loaded[metadata_path][key]
    merged["_documents"] = loaded
    merged["_entry_path"] = entry_file
    merged["_module_paths"] = {
        path
        for path in loaded
        if module_dir is not None and path.is_relative_to(module_dir)
    }
    return merged


def _effective_slots(
    class_name: str,
    classes: dict[str, Any],
    slots: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    def collect(
        name: str,
        ancestors: frozenset[str],
    ) -> dict[str, dict[str, Any]]:
        if name in ancestors:
            raise ValueError(f"Class inheritance cycle detected at {name!r}")
        definition = classes[name]
        effective: dict[str, dict[str, Any]] = {}
        bases = definition.get("mixins", []) or []
        if not isinstance(bases, list):
            raise ValueError(f"Class {name!r} mixins must be a list")
        parent = definition.get("is_a")
        if isinstance(parent, str):
            bases = [parent, *bases]
        for base in bases:
            if isinstance(base, str) and base in classes:
                effective.update(collect(base, ancestors | {name}))

        for slot_name in definition.get("slots", []) or []:
            if not isinstance(slot_name, str):
                continue
            slot_definition = slots.get(slot_name, {})
            effective[slot_name] = (
                dict(slot_definition) if isinstance(slot_definition, dict) else {}
            )

        slot_usage = definition.get("slot_usage", {})
        if isinstance(slot_usage, dict):
            for slot_name, usage in slot_usage.items():
                if isinstance(usage, dict):
                    effective.setdefault(slot_name, {}).update(usage)
        return effective

    return collect(class_name, frozenset())


def _field_type(
    range_name: Any,
    enums: dict[str, Any],
) -> str:
    if not isinstance(range_name, str):
        return "STRING"
    normalized = range_name.lower()
    if normalized in enums:
        return "ENUM"
    if normalized in {"boolean"}:
        return "BOOLEAN"
    if normalized in {"integer", "int", "float", "double", "decimal", "long"}:
        return "NUMBER"
    if normalized in {"date", "datetime", "time", "iso8601date"}:
        return "DATE"
    if normalized in {"uri", "uriorcurie", "string", "text", "wktliteral"}:
        return "STRING"
    if range_name in enums:
        return "ENUM"
    return "STRING"


def _datahub_field_type(field_type: str, nested_type: str | None = None):
    from datahub.metadata.schema_classes import (
        ArrayTypeClass,
        BooleanTypeClass,
        DateTypeClass,
        EnumTypeClass,
        NumberTypeClass,
        RecordTypeClass,
        SchemaFieldDataTypeClass,
        StringTypeClass,
    )

    if field_type == "ARRAY":
        return SchemaFieldDataTypeClass(
            type=ArrayTypeClass(
                nestedType=[nested_type] if nested_type is not None else None
            )
        )
    constructors = {
        "STRING": StringTypeClass,
        "NUMBER": NumberTypeClass,
        "BOOLEAN": BooleanTypeClass,
        "DATE": DateTypeClass,
        "ENUM": EnumTypeClass,
        "RECORD": RecordTypeClass,
    }
    return SchemaFieldDataTypeClass(type=constructors[field_type]())


def _enum_values(enum_name: str, definition: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(definition, dict):
        raise ValueError(f"Enum {enum_name!r} must be a mapping")
    values = definition.get("permissible_values", {})
    if not isinstance(values, dict):
        raise ValueError(
            f"Enum {enum_name!r} must have a permissible_values mapping"
        )
    normalized: dict[str, dict[str, Any]] = {}
    for value, value_definition in values.items():
        if not isinstance(value, str):
            raise ValueError(f"Enum {enum_name!r} contains a non-string value")
        if value_definition is None:
            normalized[value] = {}
        elif isinstance(value_definition, dict):
            normalized[value] = value_definition
        else:
            raise ValueError(
                f"Enum value {value!r} in {enum_name!r} must be a mapping"
            )
    return normalized


def _enum_node_id(enum_name: str) -> str:
    return f"hew-{_slug(enum_name)}"


def _enum_term_id(enum_name: str, value: str) -> str:
    return f"hew-{_slug(enum_name)}-{_slug(value)}"


def linkml_to_datahub(source: dict[str, Any]) -> dict[str, list[Any]]:
    """Build DataHub domains and dataset entities with schema properties."""
    from datahub.metadata.schema_classes import (
        AuditStampClass,
        DatasetKeyClass,
        DatasetPropertiesClass,
        DomainKeyClass,
        DomainPropertiesClass,
        DomainsClass,
        DomainAssociationClass,
        GlossaryNodeInfoClass,
        GlossaryNodeKeyClass,
        GlossaryTermAssociationClass,
        GlossaryTermInfoClass,
        GlossaryTermKeyClass,
        GlossaryTermsClass,
        SchemaFieldClass,
        SchemaMetadataClass,
        OtherSchemaClass,
        SubTypesClass,
    )
    from datahub.emitter.mce_builder import SYSTEM_ACTOR, get_sys_time

    classes = source["classes"]
    slots = source["slots"]
    enums = source["enums"]

    mcps: list[Any] = []
    from datahub.emitter.mcp import MetadataChangeProposalWrapper

    enum_term_urns: dict[str, list[str]] = {}
    for enum_name, enum_definition in enums.items():
        enum_node_id = _enum_node_id(enum_name)
        enum_node_urn = f"urn:li:glossaryNode:{enum_node_id}"
        enum_description = _text(enum_definition.get("description"))
        mcps.extend(
            MetadataChangeProposalWrapper.construct_many(
                enum_node_urn,
                [
                    GlossaryNodeKeyClass(name=enum_node_id),
                    GlossaryNodeInfoClass(
                        definition=enum_description or f"LinkML enum {enum_name}.",
                        name=enum_name,
                        id=enum_node_id,
                    ),
                ],
            )
        )

        term_urns: list[str] = []
        for value, value_definition in _enum_values(
            enum_name, enum_definition
        ).items():
            term_id = _enum_term_id(enum_name, value)
            term_urn = f"urn:li:glossaryTerm:{term_id}"
            term_definition = (
                _text(value_definition.get("description"))
                or _text(value_definition.get("meaning"))
                or _text(value_definition.get("text"))
                or value
            )
            custom_properties = {
                "linkml_enum": enum_name,
                "linkml_value": value,
            }
            meaning = _text(value_definition.get("meaning"))
            if meaning:
                custom_properties["linkml_meaning"] = meaning
            mcps.extend(
                MetadataChangeProposalWrapper.construct_many(
                    term_urn,
                    [
                        GlossaryTermKeyClass(name=term_id),
                        GlossaryTermInfoClass(
                            definition=term_definition,
                            termSource="INTERNAL",
                            customProperties=custom_properties,
                            id=term_id,
                            name=_text(value_definition.get("text")) or value,
                            parentNode=enum_node_urn,
                        ),
                    ],
                )
            )
            term_urns.append(term_urn)
        enum_term_urns[enum_name] = term_urns

    fallback_domain_name = (
        _text(source.get("title")) or _text(source.get("name")) or "HEW"
    )
    fallback_domain_id = _slug(fallback_domain_name)
    fallback_domain_urn = f"urn:li:domain:{fallback_domain_id}"
    mcps.extend(
        MetadataChangeProposalWrapper.construct_many(
            fallback_domain_urn,
            [
                DomainKeyClass(id=fallback_domain_id),
                DomainPropertiesClass(
                    name=fallback_domain_name,
                    description=_text(source.get("description")),
                    customProperties={
                        "linkml_id": _text(source.get("id")),
                        "linkml_name": _text(source.get("name")),
                        "linkml_version": _text(source.get("version")),
                    },
                ),
            ],
        )
    )

    domain_by_class: dict[str, str] = {}
    resource_domains: dict[str, dict[str, Any]] = {}
    for class_name, definition in classes.items():
        if not isinstance(definition, dict):
            continue
        resource_type = _effective_slots(class_name, classes, slots).get(
            "resource_type", {}
        ).get("equals_string")
        if class_name == "DatasetResource" and not resource_type:
            resource_type = "dataset"
        if not isinstance(resource_type, str):
            continue
        domain_name = _RESOURCE_DOMAIN_NAMES.get(
            resource_type,
            " ".join(part.capitalize() for part in resource_type.split("_")),
        )
        domain_id = _slug(domain_name)
        domain_urn = f"urn:li:domain:{domain_id}"
        domain_by_class[class_name] = domain_urn
        entry = resource_domains.setdefault(
            domain_id,
            {
                "name": domain_name,
                "resource_types": set(),
                "classes": set(),
            },
        )
        entry["resource_types"].add(resource_type)
        entry["classes"].add(class_name)

    for domain_id, domain in resource_domains.items():
        domain_urn = f"urn:li:domain:{domain_id}"
        class_names = sorted(domain["classes"])
        mcps.extend(
            MetadataChangeProposalWrapper.construct_many(
                domain_urn,
                [
                    DomainKeyClass(id=domain_id),
                    DomainPropertiesClass(
                        name=domain["name"],
                        description=f"HEW {domain['name'].lower()} resources.",
                        parentDomain=fallback_domain_urn,
                        customProperties={
                            "linkml_resource_types": ", ".join(
                                sorted(domain["resource_types"])
                            ),
                            "linkml_classes": ", ".join(class_names),
                        },
                    ),
                ],
            )
        )

    composite_classes = {
        slot_definition.get("range")
        for class_name in classes
        for slot_definition in _effective_slots(class_name, classes, slots).values()
        if isinstance(slot_definition.get("range"), str)
        and slot_definition.get("range") in classes
        and (
            slot_definition.get("inlined")
            or slot_definition.get("inlined_as_list")
        )
    }

    def schema_fields_for_class(
        class_name: str,
        prefix: str = "",
        ancestors: frozenset[str] = frozenset(),
    ) -> list[Any]:
        fields: list[Any] = []
        for slot_name, slot_definition in _effective_slots(
            class_name, classes, slots
        ).items():
            field_path = f"{prefix}.{slot_name}" if prefix else slot_name
            range_name = slot_definition.get("range")
            inline_class = (
                range_name
                if isinstance(range_name, str)
                and range_name in classes
                and (
                    slot_definition.get("inlined")
                    or slot_definition.get("inlined_as_list")
                )
                else None
            )
            if inline_class is not None:
                is_array = bool(
                    slot_definition.get("multivalued")
                    or slot_definition.get("inlined_as_list")
                )
                fields.append(
                    SchemaFieldClass(
                        fieldPath=field_path,
                        type=_datahub_field_type(
                            "ARRAY", "RECORD"
                        )
                        if is_array
                        else _datahub_field_type("RECORD"),
                        nativeDataType=str(range_name),
                        nullable=not bool(slot_definition.get("required")),
                        description=_text(slot_definition.get("description"))
                        or None,
                        recursive=inline_class in ancestors,
                    )
                )
                if inline_class not in ancestors:
                    fields.extend(
                        schema_fields_for_class(
                            inline_class,
                            field_path,
                            ancestors | {inline_class},
                        )
                    )
                continue

            field_type = _field_type(range_name, enums)
            is_array = bool(
                slot_definition.get("multivalued")
                or slot_definition.get("inlined_as_list")
            )
            field_glossary_terms = (
                enum_term_urns.get(range_name)
                if isinstance(range_name, str)
                else None
            )
            fields.append(
                SchemaFieldClass(
                    fieldPath=field_path,
                    type=_datahub_field_type("ARRAY", field_type)
                    if is_array
                    else _datahub_field_type(field_type),
                    nativeDataType=str(range_name) if range_name is not None else "string",
                    nullable=not bool(slot_definition.get("required")),
                    description=_text(slot_definition.get("description")) or None,
                    isPartOfKey=bool(slot_definition.get("identifier")),
                    glossaryTerms=(
                        GlossaryTermsClass(
                            terms=[
                                GlossaryTermAssociationClass(urn=term_urn)
                                for term_urn in field_glossary_terms
                            ],
                            auditStamp=AuditStampClass(
                                time=get_sys_time(),
                                actor=SYSTEM_ACTOR,
                            ),
                        )
                        if field_glossary_terms
                        else None
                    ),
                )
            )
        return fields

    for class_name, definition in classes.items():
        if (
            not isinstance(definition, dict)
            or definition.get("mixin")
            or definition.get("abstract")
            or class_name in composite_classes
        ):
            continue
        entity_name = f"hew.{class_name}"
        dataset_name = entity_name
        dataset_urn = (
            f"urn:li:dataset:(urn:li:dataPlatform:linkml,{dataset_name},PROD)"
        )
        description = _text(definition.get("description"))
        custom_properties = {
            "linkml_class": class_name,
            "linkml_schema": _text(source.get("id")),
        }
        if definition.get("is_a"):
            custom_properties["linkml_is_a"] = str(definition["is_a"])
        if definition.get("class_uri"):
            custom_properties["linkml_class_uri"] = str(definition["class_uri"])

        fields = schema_fields_for_class(class_name, ancestors=frozenset({class_name}))

        raw_schema = yaml.safe_dump(
            {"class": class_name, "slots": _effective_slots(class_name, classes, slots)},
            sort_keys=False,
            allow_unicode=True,
        )
        schema_hash = hashlib.sha1(raw_schema.encode("utf-8")).hexdigest()
        mcps.extend(
            MetadataChangeProposalWrapper.construct_many(
                dataset_urn,
                [
                    DatasetKeyClass(
                        platform="urn:li:dataPlatform:linkml",
                        name=dataset_name,
                        origin="PROD",
                    ),
                    DatasetPropertiesClass(
                        name=class_name,
                        description=description,
                        customProperties=custom_properties,
                    ),
                    SubTypesClass(typeNames=["Entity"]),
                    DomainsClass(
                        domains=[
                            domain_by_class.get(class_name, fallback_domain_urn)
                        ],
                        domainAssociations=[
                            DomainAssociationClass(
                                domain=domain_by_class.get(
                                    class_name,
                                    fallback_domain_urn,
                                ),
                                context="LinkML",
                            )
                        ],
                    ),
                    SchemaMetadataClass(
                        schemaName=class_name,
                        platform="urn:li:dataPlatform:linkml",
                        version=0,
                        hash=schema_hash,
                        platformSchema=OtherSchemaClass(rawSchema=raw_schema),
                        fields=fields,
                        dataset=dataset_urn,
                        cluster="PROD",
                        primaryKeys=[
                            field.fieldPath for field in fields if field.isPartOfKey
                        ],
                    ),
                ],
            )
        )

    return {"mcps": mcps}


def convert_file(
    input_path: Path,
    output_path: Path | None = None,
) -> list[Any]:
    """Convert a LinkML entry YAML file into DataHub metadata proposals."""
    source = load_linkml_schema(input_path)
    mcps = linkml_to_datahub(source)["mcps"]
    if output_path is not None:
        rendered = []
        for wrapper in mcps:
            mcp = wrapper.make_mcp()
            obj = mcp.to_obj()
            rendered.append(
                json.dumps(
                    obj,
                    sort_keys=True,
                    default=lambda value: value.decode()
                    if isinstance(value, bytes)
                    else str(value),
                )
            )
        output_path.write_text(
            "\n".join(rendered) + ("\n" if rendered else ""),
            encoding="utf-8",
        )
    elif sys.stdout.isatty():
        sys.stdout.write(f"Converted {len(mcps)} DataHub metadata proposals.\n")
    return mcps


def load_linkml_entities(
    input_path: str | Path,
    config: DataHubConfig | None = None,
) -> None:
    """Load LinkML domains and entity properties into DataHub."""
    from datahub.emitter.rest_emitter import DataHubRestEmitter

    datahub_config = config or DataHubConfig.from_env()
    source = load_linkml_schema(Path(input_path))
    mcps = linkml_to_datahub(source)["mcps"]
    emitter = DataHubRestEmitter(
        gms_server=datahub_config.server,
        token=datahub_config.token,
        ca_certificate_path=datahub_config.ca_certificate_path,
        client_certificate_path=datahub_config.client_certificate_path,
        client_key_path=datahub_config.client_key_path,
        disable_ssl_verification=datahub_config.disable_ssl_verification,
    )
    try:
        emitter.emit_mcps(mcps)
    finally:
        emitter.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert LinkML YAML classes and slots into DataHub entities and properties."
    )
    parser.add_argument(
        "input",
        type=Path,
        help=(
            "Path to a LinkML entry YAML or schema/modules directory, "
            "such as hew-model/schema/hew.yaml"
        ),
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Write DataHub metadata proposals as JSON Lines instead of loading",
    )
    parser.add_argument(
        "--server",
        help="DataHub GMS URL (overridden by DATAHUB_GMS_URL when set)",
    )
    args = parser.parse_args()

    if args.output:
        convert_file(args.input, args.output)
        return

    config = DataHubConfig(server=args.server or "http://localhost:8080")
    load_linkml_entities(args.input, config)


if __name__ == "__main__":
    main()

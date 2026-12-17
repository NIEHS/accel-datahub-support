"""Crosswalk HEW publication JSON-LD into DataHub dataset proposals."""

from __future__ import annotations

import json
from typing import Any

from accel_datahub.jsonld import JsonLdNormalizer


class PublicationJsonLdCrosswalk(JsonLdNormalizer):
    """Convert HEW LiteratureResource JSON-LD into DataHub MCP JSON."""

    def __init__(
        self,
        context: dict[str, Any] | None = None,
        domain_urn: str = "urn:li:domain:publication",
    ) -> None:
        super().__init__(context)
        self._domain_urn = domain_urn

    def crosswalk(
        self, document: dict[str, Any] | list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Return JSON-serializable DataHub proposals for publication records."""
        from datahub.emitter.mcp import MetadataChangeProposalWrapper
        from datahub.metadata.schema_classes import (
            DatasetKeyClass,
            DatasetPropertiesClass,
            DomainAssociationClass,
            DomainsClass,
            SubTypesClass,
        )

        records: list[dict[str, Any]] = []
        for source_document in self._documents(document):
            raw_document = self._unwrap_record(source_document)
            terms = dict(self._context)
            if "@context" in raw_document:
                terms.update(self._context_mapping(raw_document["@context"], terms))
            normalized = self._normalize_value(raw_document, terms)
            record_id = self._identifier(
                normalized.get("@id") or normalized.get("id")
            )
            if record_id is None:
                raise ValueError(
                    "Each HEW publication JSON-LD document must have an @id"
                )
            normalized["@id"] = record_id
            records.append(normalized)

        records_by_id: dict[str, dict[str, Any]] = {}
        for record in records:
            record_id = record["@id"]
            if record_id in records_by_id:
                raise ValueError(f"Duplicate JSON-LD @id in input: {record_id}")
            records_by_id[record_id] = record

        proposals: list[Any] = []
        for source_id, record in records_by_id.items():
            title = record.get("title") or record.get("name") or self._local_name(
                source_id
            )
            description = (
                record.get("description")
                or record.get("abstract")
                or f"HEW publication {title}."
            )
            dataset_name = (
                "hew.LiteratureResource."
                f"{self._stable_id('hew-publication', source_id)}"
            )
            dataset_urn = self._dataset_urn(dataset_name)

            custom_properties: dict[str, str] = {
                "jsonld_id": source_id,
                "linkml_class": "LiteratureResource",
                "datahub_entity_class": "LiteratureResource",
            }
            types = record.get("@type", [])
            if not isinstance(types, list):
                types = [types]
            type_names = [
                self._local_name(item) for item in types if isinstance(item, str)
            ]
            if type_names:
                custom_properties["jsonld_type"] = ", ".join(sorted(type_names))

            excluded = {
                "@id",
                "@type",
                "id",
                "title",
                "name",
                "description",
            }
            for key, value in record.items():
                if key not in excluded and value is not None:
                    custom_properties[key] = json.dumps(
                        value, sort_keys=True, ensure_ascii=False
                    )

            proposals.extend(
                MetadataChangeProposalWrapper.construct_many(
                    dataset_urn,
                    [
                        DatasetKeyClass(
                            platform="urn:li:dataPlatform:linkml",
                            name=dataset_name,
                            origin="PROD",
                        ),
                        DatasetPropertiesClass(
                            name=str(title),
                            description=str(description),
                            customProperties=custom_properties,
                        ),
                        SubTypesClass(typeNames=["Entity", "LiteratureResource"]),
                        DomainsClass(
                            domains=[self._domain_urn],
                            domainAssociations=[
                                DomainAssociationClass(
                                    domain=self._domain_urn,
                                    context="HEW LiteratureResource",
                                )
                            ],
                        ),
                    ],
                )
            )

        serialized = [
            json.loads(
                json.dumps(
                    proposal.make_mcp().to_obj(),
                    default=lambda value: value.decode()
                    if isinstance(value, bytes)
                    else str(value),
                )
            )
            for proposal in proposals
        ]
        return {"proposals": serialized}

    @staticmethod
    def _unwrap_record(record: dict[str, Any]) -> dict[str, Any]:
        current = record
        while True:
            record_keys = ("@id", "id", "@graph", "@context", "@type")
            if any(key in current for key in record_keys):
                return current
            nested = current.get("jsonld")
            if not isinstance(nested, dict):
                nested = current.get("data")
            if not isinstance(nested, dict) or not any(
                key in nested for key in record_keys
            ):
                return current
            current = nested

    @staticmethod
    def _dataset_urn(dataset_name: str) -> str:
        return (
            "urn:li:dataset:(urn:li:dataPlatform:linkml,"
            f"{dataset_name},PROD)"
        )

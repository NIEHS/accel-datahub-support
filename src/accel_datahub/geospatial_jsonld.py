"""Crosswalk HEW geospatial JSON-LD and load the resulting DataHub proposals."""

from __future__ import annotations

import json
from typing import Any

from accel_datahub.config import DataHubConfig
from accel_datahub.jsonld import JsonLdNormalizer


class GeospatialJsonLdCrosswalk(JsonLdNormalizer):
    """Convert HEW geospatial JSON-LD documents into DataHub MCP JSON."""

    def __init__(
        self,
        context: dict[str, Any] | None = None,
        domain_urn: str = "urn:li:domain:geospatial-data-set",
    ) -> None:
        super().__init__(context)
        self._domain_urn = domain_urn

    def crosswalk(self, document: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any]:
        """Return JSON-serializable DataHub MCP proposals for the JSON-LD input."""
        from datahub.emitter.mcp import MetadataChangeProposalWrapper
        from datahub.metadata.schema_classes import (
            DatasetKeyClass,
            DatasetPropertiesClass,
            DomainAssociationClass,
            DomainsClass,
            GlossaryNodeInfoClass,
            GlossaryNodeKeyClass,
            StatusClass,
            SubTypesClass,
        )

        raw_documents = self._documents(document)
        records: list[dict[str, Any]] = []
        for raw_document in raw_documents:
            terms = dict(self._context)
            if "@context" in raw_document:
                terms.update(
                    self._context_mapping(raw_document["@context"], terms)
                )
            if (
                isinstance(raw_document.get("jsonld"), dict)
                and "@id" not in raw_document
                and "id" not in raw_document
            ):
                raw_document = raw_document["jsonld"]
                if "@context" in raw_document:
                    terms.update(
                        self._context_mapping(raw_document["@context"], terms)
                    )
            normalized = self._normalize_value(raw_document, terms)
            record_id = self._identifier(normalized.get("@id"))
            if record_id is None:
                raise ValueError("Each geospatial JSON-LD document must have an @id")
            normalized["@id"] = record_id
            normalized["_terms"] = terms
            records.append(normalized)

        records_by_id: dict[str, dict[str, Any]] = {}
        for record in records:
            record_id = record["@id"]
            if record_id in records_by_id:
                raise ValueError(f"Duplicate JSON-LD @id in input: {record_id}")
            records_by_id[record_id] = record

        nodes = {
            record["@id"]: record for record in records if self._is_collection(record)
        }
        resources_by_id = {
            record["@id"]: record
            for record in records
            if not self._is_collection(record)
        }

        memberships: dict[str, set[str]] = {}
        for source_id, node in nodes.items():
            for field in ("collection_members", "collection_members_details"):
                for member_id in self._refs(node.get(field)):
                    memberships.setdefault(member_id, set()).add(source_id)

        proposals: list[Any] = []
        for source_id, node in nodes.items():
            name = node.get("title") or node.get("name") or self._local_name(source_id)
            description = node.get("description") or (
                f"HEW geospatial collection {name}."
            )
            parent_refs = self._refs(
                node.get("parent_node")
                or node.get("parent_category")
                or node.get("parent_collection")
            )
            if len(set(parent_refs)) > 1:
                raise ValueError(f"Glossary node {source_id!r} has more than one parent")
            parent_node = self._node_urn(parent_refs[0]) if parent_refs else None
            node_id = self._stable_id("hew-category", source_id)
            proposals.extend(
                MetadataChangeProposalWrapper.construct_many(
                    self._node_urn(source_id),
                    [
                        GlossaryNodeKeyClass(name=node_id),
                        GlossaryNodeInfoClass(
                            id=node_id,
                            name=str(name),
                            definition=str(description),
                            parentNode=parent_node,
                            customProperties={"jsonld_id": source_id},
                        ),
                    ],
                )
            )

        collections_by_resource: dict[str, list[str]] = {}
        for source_id, record in resources_by_id.items():
            collection_ids = set(memberships.get(source_id, set()))
            for field in ("collection", "collection_id", "category", "parent_node"):
                collection_ids.update(self._refs(record.get(field)))
            collections_by_resource[source_id] = sorted(collection_ids)
            for collection_id in sorted(collection_ids):
                if collection_id in nodes:
                    continue
                nodes[collection_id] = {
                    "@id": collection_id,
                    "name": self._local_name(collection_id),
                    "description": (
                        f"HEW geospatial category "
                        f"{self._local_name(collection_id)}."
                    ),
                }
                node_id = self._stable_id("hew-category", collection_id)
                proposals.extend(
                    MetadataChangeProposalWrapper.construct_many(
                        self._node_urn(collection_id),
                        [
                            GlossaryNodeKeyClass(name=node_id),
                            GlossaryNodeInfoClass(
                                id=node_id,
                                name=nodes[collection_id]["name"],
                                definition=nodes[collection_id]["description"],
                                customProperties={"jsonld_id": collection_id},
                            ),
                        ],
                    )
                )

        for source_id, record in resources_by_id.items():
            title = record.get("title") or record.get("name") or self._local_name(source_id)
            description = record.get("description") or (
                f"HEW geospatial resource {title}."
            )
            dataset_name = (
                "hew.GeospatialResource."
                f"{self._stable_id('hew-geospatial', source_id)}"
            )
            dataset_urn = self._dataset_urn(dataset_name)

            custom_properties: dict[str, str] = {
                "jsonld_id": source_id,
                "linkml_class": "GeospatialResource",
                "datahub_entity_class": "GeospatialResource",
            }
            collection_urns = sorted(
                self._node_urn(item) for item in collections_by_resource[source_id]
            )
            if collection_urns:
                custom_properties["collection_urns"] = json.dumps(collection_urns)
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
                "_terms",
                "title",
                "name",
                "description",
                "collection_members",
                "collection",
                "collection_id",
                "category",
                "parent_node",
                "parent_category",
                "parent_collection",
            }
            for key, value in record.items():
                if key not in excluded and value is not None:
                    custom_properties[key] = json.dumps(
                        value, sort_keys=True, ensure_ascii=False
                    )

            proposals.extend(
                MetadataChangeProposalWrapper.construct_many(
                    self._legacy_term_urn(source_id),
                    [StatusClass(removed=True)],
                )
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
                        SubTypesClass(typeNames=["Entity", "GeospatialResource"]),
                        DomainsClass(
                            domains=[self._domain_urn],
                            domainAssociations=[
                                DomainAssociationClass(
                                    domain=self._domain_urn,
                                    context="HEW GeospatialResource",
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

    @classmethod
    def _node_urn(cls, source_id: str) -> str:
        return f"urn:li:glossaryNode:{cls._stable_id('hew-category', source_id)}"

    @classmethod
    def _legacy_term_urn(cls, source_id: str) -> str:
        return f"urn:li:glossaryTerm:{cls._stable_id('hew-geospatial', source_id)}"

    @staticmethod
    def _dataset_urn(dataset_name: str) -> str:
        return (
            "urn:li:dataset:(urn:li:dataPlatform:linkml,"
            f"{dataset_name},PROD)"
        )

    @classmethod
    def _is_collection(cls, record: dict[str, Any]) -> bool:
        types = record.get("@type", [])
        if not isinstance(types, list):
            types = [types]
        normalized_types = {
            cls._local_name(item) for item in types if isinstance(item, str)
        }
        return bool(
            normalized_types
            & {"ResourceCollection", "Collection", "Category", "GlossaryNode"}
        )


class DataHubJsonLoader:
    """Load DataHub MCP JSON generated by :class:`GeospatialJsonLdCrosswalk`."""

    def load(
        self,
        datahub_document: dict[str, Any],
        config: DataHubConfig,
    ) -> int:
        """Emit the serialized MCP proposals using the supplied DataHub config."""
        from datahub.emitter.mcp import MetadataChangeProposalWrapper
        from datahub.emitter.rest_emitter import DataHubRestEmitter

        if not isinstance(config, DataHubConfig):
            raise TypeError("config must be a DataHubConfig instance")
        if not isinstance(datahub_document, dict):
            raise ValueError("DataHub input must be a JSON object")
        proposals = datahub_document.get("proposals")
        if not isinstance(proposals, list):
            raise ValueError("DataHub input must contain a 'proposals' list")

        mcps = []
        for index, proposal in enumerate(proposals):
            if not isinstance(proposal, dict):
                raise ValueError(f"Proposal {index} must be a JSON object")
            for field in ("entityType", "entityUrn", "changeType", "aspectName", "aspect"):
                if field not in proposal:
                    raise ValueError(f"Proposal {index} is missing {field!r}")
            mcps.append(MetadataChangeProposalWrapper.from_obj(proposal))

        emitter = DataHubRestEmitter(
            gms_server=config.server,
            token=config.token,
            ca_certificate_path=config.ca_certificate_path,
            client_certificate_path=config.client_certificate_path,
            client_key_path=config.client_key_path,
            disable_ssl_verification=config.disable_ssl_verification,
        )
        try:
            if mcps:
                emitter.emit_mcps(mcps)
        finally:
            emitter.close()
        return len(mcps)

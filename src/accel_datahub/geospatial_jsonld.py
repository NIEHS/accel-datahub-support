"""Crosswalk HEW geospatial JSON-LD and load the resulting DataHub proposals."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from accel_datahub.config import DataHubConfig


class GeospatialJsonLdCrosswalk:
    """Convert HEW geospatial JSON-LD documents into DataHub MCP JSON."""

    def __init__(
        self,
        context: dict[str, Any] | None = None,
        domain_urn: str = "urn:li:domain:geospatial-data-set",
    ) -> None:
        self._context = self._context_mapping(context)
        self._domain_urn = domain_urn

    def crosswalk(self, document: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any]:
        """Return JSON-serializable DataHub MCP proposals for the JSON-LD input."""
        from datahub.emitter.mcp import MetadataChangeProposalWrapper
        from datahub.metadata.schema_classes import (
            DomainAssociationClass,
            DomainsClass,
            GlossaryNodeInfoClass,
            GlossaryNodeKeyClass,
            GlossaryRelatedTermsClass,
            GlossaryTermInfoClass,
            GlossaryTermKeyClass,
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
        terms_by_id = {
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

        parent_by_term: dict[str, str | None] = {}
        for source_id, record in terms_by_id.items():
            parent_ids = set(memberships.get(source_id, set()))
            for field in ("collection", "collection_id", "category", "parent_node"):
                parent_ids.update(self._refs(record.get(field)))
            if len(parent_ids) > 1:
                raise ValueError(
                    f"Glossary term {source_id!r} maps to multiple parent nodes; "
                    "DataHub glossary terms support one parent node."
                )
            parent_id = next(iter(parent_ids), None)
            parent_by_term[source_id] = parent_id
            if parent_id is not None and parent_id not in nodes:
                nodes[parent_id] = {
                    "@id": parent_id,
                    "name": self._local_name(parent_id),
                    "description": (
                        f"HEW geospatial category {self._local_name(parent_id)}."
                    ),
                }
                node_id = self._stable_id("hew-category", parent_id)
                proposals.extend(
                    MetadataChangeProposalWrapper.construct_many(
                        self._node_urn(parent_id),
                        [
                            GlossaryNodeKeyClass(name=node_id),
                            GlossaryNodeInfoClass(
                                id=node_id,
                                name=nodes[parent_id]["name"],
                                definition=nodes[parent_id]["description"],
                                customProperties={"jsonld_id": parent_id},
                            ),
                        ],
                    )
                )

        for source_id, record in terms_by_id.items():
            title = record.get("title") or record.get("name") or self._local_name(source_id)
            description = record.get("description") or (
                f"HEW geospatial resource {title}."
            )
            term_id = self._stable_id("hew-geospatial", source_id)
            parent_id = parent_by_term[source_id]
            parent_node = self._node_urn(parent_id) if parent_id else None

            custom_properties: dict[str, str] = {
                "jsonld_id": source_id,
                "datahub_entity_class": "GeospatialResource",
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
                "related_resources",
                "related_mappings",
                "related_terms",
            }
            for key, value in record.items():
                if key not in excluded and value is not None:
                    custom_properties[key] = json.dumps(
                        value, sort_keys=True, ensure_ascii=False
                    )

            proposals.extend(
                MetadataChangeProposalWrapper.construct_many(
                    self._term_urn(source_id),
                    [
                        GlossaryTermKeyClass(name=term_id),
                        GlossaryTermInfoClass(
                            id=term_id,
                            name=str(title),
                            definition=str(description),
                            termSource="EXTERNAL",
                            customProperties=custom_properties,
                            parentNode=parent_node,
                        ),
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

            outgoing_ids: set[str] = set()
            for field in (
                "related_resources",
                "related_resources_details",
                "related_mappings",
                "related_terms",
            ):
                outgoing_ids.update(self._refs(record.get(field)))
            outgoing_urns = sorted(self._term_urn(item) for item in outgoing_ids)
            proposals.extend(
                MetadataChangeProposalWrapper.construct_many(
                    self._term_urn(source_id),
                    [GlossaryRelatedTermsClass(relatedTerms=outgoing_urns)],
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
    def _context_mapping(
        cls, value: Any, fallback: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if value is None:
            return {}
        if isinstance(value, list):
            merged: dict[str, Any] = {}
            for entry in value:
                merged.update(cls._context_mapping(entry, fallback))
            return merged
        if isinstance(value, str):
            if fallback:
                return dict(fallback)
            raise ValueError(
                "Remote JSON-LD @context values are not fetched. "
                "Pass the context object to GeospatialJsonLdCrosswalk."
            )
        if not isinstance(value, dict):
            raise ValueError("JSON-LD @context must be an object or object list")
        if "@context" in value and len(value) == 1:
            return cls._context_mapping(value["@context"], fallback)
        return value

    @classmethod
    def _context_iri(cls, value: str, terms: dict[str, Any]) -> str:
        if value.startswith("@"):
            return value
        if value in terms:
            definition = terms[value]
            iri = definition.get("@id") if isinstance(definition, dict) else definition
            if isinstance(iri, str) and iri != value:
                return cls._context_iri(iri, terms)
        if ":" in value:
            prefix, suffix = value.split(":", 1)
            namespace = terms.get(prefix)
            if isinstance(namespace, str):
                return namespace + suffix
            if isinstance(namespace, dict) and isinstance(namespace.get("@id"), str):
                return namespace["@id"] + suffix
        return value

    @staticmethod
    def _local_name(value: str) -> str:
        return value.rsplit("#", 1)[-1].rsplit("/", 1)[-1].rsplit(":", 1)[-1]

    @classmethod
    def _normalize_value(cls, value: Any, terms: dict[str, Any]) -> Any:
        if isinstance(value, list):
            return [cls._normalize_value(item, terms) for item in value]
        if not isinstance(value, dict):
            return value

        nested_terms = dict(terms)
        if "@context" in value:
            nested_terms.update(cls._context_mapping(value["@context"], nested_terms))
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if key == "@context":
                continue
            expanded_key = cls._context_iri(key, nested_terms)
            if expanded_key in {"@id", "@type"}:
                normalized_key = expanded_key
            else:
                normalized_key = cls._local_name(expanded_key)
            if normalized_key in normalized:
                raise ValueError(
                    f"JSON-LD properties collide after normalization: {normalized_key!r}"
                )

            definition = nested_terms.get(key)
            iri_value = (
                isinstance(definition, dict) and definition.get("@type") == "@id"
            )
            scoped_terms = dict(nested_terms)
            if isinstance(definition, dict) and "@context" in definition:
                scoped_terms.update(
                    cls._context_mapping(definition["@context"], scoped_terms)
                )

            def normalize_property_value(property_value: Any) -> Any:
                if isinstance(property_value, list):
                    return [
                        normalize_property_value(entry) for entry in property_value
                    ]
                if isinstance(property_value, str) and iri_value:
                    return cls._context_iri(property_value, scoped_terms)
                return cls._normalize_value(property_value, scoped_terms)

            if normalized_key in {"@id", "@type"}:
                if isinstance(item, list):
                    normalized_item = [
                        cls._context_iri(entry, nested_terms)
                        if isinstance(entry, str)
                        else cls._normalize_value(entry, nested_terms)
                        for entry in item
                    ]
                elif isinstance(item, str):
                    normalized_item = cls._context_iri(item, nested_terms)
                else:
                    normalized_item = cls._normalize_value(item, nested_terms)
            else:
                normalized_item = normalize_property_value(item)
            normalized[normalized_key] = normalized_item
        return normalized

    @classmethod
    def _documents(
        cls, document: dict[str, Any] | list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if isinstance(document, dict) and "@graph" in document:
            graph_context = document.get("@context")
            document = document["@graph"]
            if graph_context is not None and isinstance(document, list):
                document = [
                    {"@context": graph_context, **record}
                    if isinstance(record, dict) and "@context" not in record
                    else record
                    for record in document
                ]
        if isinstance(document, dict):
            document = [document]
        if not isinstance(document, list) or not all(
            isinstance(record, dict) for record in document
        ):
            raise ValueError("JSON-LD input must be an object or a list of objects")
        return document

    @staticmethod
    def _identifier(value: Any) -> str | None:
        if isinstance(value, dict):
            value = value.get("@id") or value.get("reference_id") or value.get("id")
        if not isinstance(value, str) or not value.strip():
            return None
        return value.strip()

    @classmethod
    def _refs(cls, value: Any) -> list[str]:
        values = value if isinstance(value, list) else [value]
        return [
            reference
            for item in values
            if (reference := cls._identifier(item)) is not None
        ]

    @staticmethod
    def _stable_id(prefix: str, source_id: str) -> str:
        digest = hashlib.sha256(source_id.encode("utf-8")).hexdigest()
        return f"{prefix}-{digest}"

    @classmethod
    def _term_urn(cls, source_id: str) -> str:
        return f"urn:li:glossaryTerm:{cls._stable_id('hew-geospatial', source_id)}"

    @classmethod
    def _node_urn(cls, source_id: str) -> str:
        return f"urn:li:glossaryNode:{cls._stable_id('hew-category', source_id)}"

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

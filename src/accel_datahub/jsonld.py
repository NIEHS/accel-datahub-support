"""Shared JSON-LD normalization helpers for HEW crosswalks."""

from __future__ import annotations

import hashlib
from typing import Any


class JsonLdNormalizer:
    """Normalize compact JSON-LD keys and identifiers without fetching contexts."""

    def __init__(self, context: dict[str, Any] | None = None) -> None:
        self._context = self._context_mapping(context)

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
                f"Pass the context object to {cls.__name__}."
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
                    "JSON-LD properties collide after normalization: "
                    f"{normalized_key!r}"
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

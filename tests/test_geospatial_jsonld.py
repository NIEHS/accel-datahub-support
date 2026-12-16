import hashlib
import json
import os
import unittest
from unittest.mock import Mock, patch

from accel_datahub.config import DataHubConfig
from accel_datahub.geospatial_jsonld import (
    DataHubJsonLoader,
    GeospatialJsonLdCrosswalk,
)


class GeospatialJsonLdCrosswalkTests(unittest.TestCase):
    context = {
        "id": "@id",
        "title": {"@id": "dcterms:title"},
        "description": {"@id": "schema:description"},
        "dcterms": "http://purl.org/dc/terms/",
        "schema": "https://schema.org/",
        "resource_type": {"@id": "resource_type"},
        "collection_members": {"@id": "collection_members", "@type": "@id"},
        "related_resources": {"@id": "related_resources", "@type": "@id"},
    }

    def setUp(self):
        self.crosswalk = GeospatialJsonLdCrosswalk(context=self.context)

    @staticmethod
    def _aspect(datahub_document, urn, name):
        proposal = next(
            proposal
            for proposal in datahub_document["proposals"]
            if proposal["entityUrn"] == urn and proposal["aspectName"] == name
        )
        return json.loads(proposal["aspect"]["value"])

    @staticmethod
    def _dataset_urn(source_id):
        digest = hashlib.sha256(source_id.encode()).hexdigest()
        name = f"hew.GeospatialResource.hew-geospatial-{digest}"
        return f"urn:li:dataset:(urn:li:dataPlatform:linkml,{name},PROD)"

    @staticmethod
    def _legacy_term_urn(source_id):
        digest = hashlib.sha256(source_id.encode()).hexdigest()
        return f"urn:li:glossaryTerm:hew-geospatial-{digest}"

    def test_crosswalks_collection_and_related_resource_documents(self):
        collection_id = "https://example.org/collections/observations"
        first_id = "https://example.org/datasets/temperature"
        second_id = "https://example.org/datasets/precipitation"
        datahub_document = self.crosswalk.crosswalk(
            [
                {
                    "@context": self.context,
                    "@id": collection_id,
                    "@type": "ResourceCollection",
                    "title": "Climate observations",
                    "collection_members": [first_id, second_id],
                },
                {
                    "@context": self.context,
                    "@id": first_id,
                    "@type": "GeospatialResource",
                    "title": "Temperature",
                    "description": "Gridded temperature",
                    "resource_type": "geospatial_dataset",
                    "related_resources": [second_id],
                    "grid_definition": {"srid": 4326},
                },
                {
                    "@context": self.context,
                    "@id": second_id,
                    "@type": "GeospatialResource",
                    "title": "Precipitation",
                    "resource_type": "geospatial_dataset",
                },
            ]
        )
        collection_node_id = (
            "hew-category-" + hashlib.sha256(collection_id.encode()).hexdigest()
        )
        first_urn = self._dataset_urn(first_id)
        second_urn = self._dataset_urn(second_id)

        node = self._aspect(
            datahub_document,
            f"urn:li:glossaryNode:{collection_node_id}",
            "glossaryNodeInfo",
        )
        self.assertEqual(node["name"], "Climate observations")
        dataset = self._aspect(datahub_document, first_urn, "datasetProperties")
        self.assertEqual(dataset["name"], "Temperature")
        self.assertEqual(
            dataset["customProperties"]["grid_definition"],
            '{"srid": 4326}',
        )
        self.assertEqual(
            json.loads(dataset["customProperties"]["collection_urns"]),
            [f"urn:li:glossaryNode:{collection_node_id}"],
        )
        self.assertEqual(
            json.loads(dataset["customProperties"]["related_resources"]),
            [second_id],
        )
        self.assertEqual(
            self._aspect(datahub_document, first_urn, "domains")["domains"],
            ["urn:li:domain:geospatial-data-set"],
        )
        self.assertEqual(
            self._aspect(datahub_document, first_urn, "subTypes")["typeNames"],
            ["Entity", "GeospatialResource"],
        )
        legacy_term_urn = self._legacy_term_urn(first_id)
        retirement = next(
            proposal
            for proposal in datahub_document["proposals"]
            if proposal["entityUrn"] == legacy_term_urn
            and proposal["aspectName"] == "status"
        )
        self.assertEqual(
            json.loads(retirement["aspect"]["value"]),
            {"removed": True},
        )
        self.assertFalse(
            any(
                proposal["aspectName"] == "glossaryTermInfo"
                and proposal["entityUrn"] in {
                    self._legacy_term_urn(first_id),
                    self._legacy_term_urn(second_id),
                }
                for proposal in datahub_document["proposals"]
            )
        )

    def test_ids_remain_stable_when_document_metadata_changes(self):
        source_id = "https://example.org/datasets/stable"
        original = {
            "@context": self.context,
            "@id": source_id,
            "title": "Old title",
            "resource_type": "geospatial_dataset",
        }
        updated = {**original, "title": "New title"}

        original_output = self.crosswalk.crosswalk(original)
        updated_output = self.crosswalk.crosswalk(updated)
        self.assertEqual(
            {
                proposal["entityUrn"]
                for proposal in original_output["proposals"]
                if proposal["entityType"] == "dataset"
            },
            {
                proposal["entityUrn"]
                for proposal in updated_output["proposals"]
                if proposal["entityType"] == "dataset"
            },
        )

    def test_expands_graph_context_and_compact_relationship_ids(self):
        source_id = "https://example.org/datasets/source"
        target_id = "https://example.org/datasets/target"
        graph_context = {
            **self.context,
            "hew": "https://example.org/datasets/",
        }
        datahub_document = self.crosswalk.crosswalk(
            {
                "@context": graph_context,
                "@graph": [
                    {
                        "@id": "hew:source",
                        "title": "Source",
                        "related_resources": ["hew:target"],
                    },
                    {"@id": "hew:target", "title": "Target"},
                ],
            }
        )
        source_urn = self._dataset_urn(source_id)
        self.assertEqual(
            json.loads(
                self._aspect(
                    datahub_document, source_urn, "datasetProperties"
                )["customProperties"]["related_resources"]
            ),
            [target_id],
        )

    def test_supports_multiple_collections_and_rejects_remote_contexts(self):
        source_id = "https://example.org/datasets/ambiguous"
        datahub_document = self.crosswalk.crosswalk(
            {
                "@context": self.context,
                "@id": source_id,
                "collection": [
                    "https://example.org/collections/one",
                    "https://example.org/collections/two",
                ],
            }
        )
        collection_urns = json.loads(
            self._aspect(
                datahub_document,
                self._dataset_urn(source_id),
                "datasetProperties",
            )["customProperties"]["collection_urns"]
        )
        self.assertEqual(
            len(collection_urns),
            2,
        )
        with self.assertRaisesRegex(ValueError, "Remote JSON-LD"):
            GeospatialJsonLdCrosswalk().crosswalk(
                {
                    "@context": "https://example.org/context.jsonld",
                    "@id": "https://example.org/datasets/remote-context",
                }
            )

    def test_uses_explicit_context_for_remote_context_reference(self):
        datahub_document = self.crosswalk.crosswalk(
            {
                "@context": "https://example.org/context.jsonld",
                "@id": "https://example.org/datasets/with-inline-context",
                "title": "Inline context",
            }
        )
        self.assertEqual(
            self._aspect(
                datahub_document,
                self._dataset_urn(
                    "https://example.org/datasets/with-inline-context"
                ),
                "datasetProperties",
            )["name"],
            "Inline context",
        )


class DataHubJsonLoaderTests(unittest.TestCase):
    @patch("datahub.emitter.rest_emitter.DataHubRestEmitter")
    def test_loads_crosswalk_proposals_using_supplied_config(self, emitter_class):
        with patch.dict(os.environ, {}, clear=True):
            config = DataHubConfig(
                server="https://datahub.example.com/gms",
                token="test-token",
                ca_certificate_path="/certs/ca.pem",
            )
        output = GeospatialJsonLdCrosswalk().crosswalk(
            {
                "@id": "https://example.org/datasets/one",
                "title": "One",
            }
        )

        emitter = Mock()
        emitter_class.return_value = emitter
        emitted_count = DataHubJsonLoader().load(output, config)

        self.assertGreater(emitted_count, 0)
        emitter_class.assert_called_once_with(
            gms_server="https://datahub.example.com/gms",
            token="test-token",
            ca_certificate_path="/certs/ca.pem",
            client_certificate_path=None,
            client_key_path=None,
            disable_ssl_verification=False,
        )
        emitted = emitter.emit_mcps.call_args.args[0]
        self.assertTrue(emitted)
        expected_urn = GeospatialJsonLdCrosswalkTests._dataset_urn(
            "https://example.org/datasets/one"
        )
        self.assertEqual(
            next(
                proposal.entityUrn
                for proposal in emitted
                if proposal.entityType == "dataset"
            ),
            expected_urn,
        )
        emitter.close.assert_called_once_with()

    def test_rejects_json_without_proposal_list(self):
        with patch.dict(os.environ, {}, clear=True):
            config = DataHubConfig()
        with self.assertRaisesRegex(ValueError, "'proposals' list"):
            DataHubJsonLoader().load({}, config)


if __name__ == "__main__":
    unittest.main()

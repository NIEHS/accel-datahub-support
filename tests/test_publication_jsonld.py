import hashlib
import json
import unittest
from unittest.mock import Mock, patch

from accel_datahub.config import DataHubConfig
from accel_datahub.geospatial_jsonld import DataHubJsonLoader
from accel_datahub.publication_jsonld import PublicationJsonLdCrosswalk


class PublicationJsonLdCrosswalkTests(unittest.TestCase):
    context = {
        "id": "@id",
        "type": "@type",
    }

    @staticmethod
    def _aspect(document, urn, name):
        proposal = next(
            proposal
            for proposal in document["proposals"]
            if proposal["entityUrn"] == urn and proposal["aspectName"] == name
        )
        return json.loads(proposal["aspect"]["value"])

    @staticmethod
    def _dataset_urn(source_id):
        digest = hashlib.sha256(source_id.encode()).hexdigest()
        name = f"hew.LiteratureResource.hew-publication-{digest}"
        return f"urn:li:dataset:(urn:li:dataPlatform:linkml,{name},PROD)"

    def test_crosswalks_hew_publication_and_preserves_jsonld_properties(self):
        source_id = "https://example.org/publications/123"
        document = PublicationJsonLdCrosswalk().crosswalk(
            {
                "@context": self.context,
                "@id": source_id,
                "@type": ["LiteratureResource", "ScholarlyArticle"],
                "title": "Heat and health",
                "abstract": "A study of heat exposure.",
                "doi": "10.1234/example",
                "authors": [{"id": "PERSON:smith", "family_name": "Smith"}],
            }
        )
        dataset_urn = self._dataset_urn(source_id)

        dataset = self._aspect(document, dataset_urn, "datasetProperties")
        self.assertEqual(dataset["name"], "Heat and health")
        self.assertEqual(dataset["description"], "A study of heat exposure.")
        self.assertEqual(
            json.loads(dataset["customProperties"]["authors"]),
            [{"@id": "PERSON:smith", "family_name": "Smith"}],
        )
        self.assertEqual(
            self._aspect(document, dataset_urn, "domains")["domains"],
            ["urn:li:domain:publication"],
        )
        self.assertEqual(
            self._aspect(document, dataset_urn, "subTypes")["typeNames"],
            ["Entity", "LiteratureResource"],
        )

    def test_accepts_accelerator_envelope_and_keeps_stable_dataset_identity(self):
        source_id = "HEWRES:laserai_123"
        crosswalk = PublicationJsonLdCrosswalk(context=self.context)
        first = crosswalk.crosswalk(
            {"data": {"@id": source_id, "title": "Original title"}}
        )
        updated = crosswalk.crosswalk(
            {"data": {"@id": source_id, "title": "Updated title"}}
        )
        self.assertEqual(
            {proposal["entityUrn"] for proposal in first["proposals"]},
            {proposal["entityUrn"] for proposal in updated["proposals"]},
        )
        self.assertEqual(
            self._aspect(updated, self._dataset_urn(source_id), "datasetProperties")[
                "name"
            ],
            "Updated title",
        )

    def test_rejects_publication_without_an_identifier(self):
        with self.assertRaisesRegex(ValueError, "must have an @id"):
            PublicationJsonLdCrosswalk().crosswalk({"title": "No identifier"})


class PublicationDataHubLoaderTests(unittest.TestCase):
    @patch("datahub.emitter.rest_emitter.DataHubRestEmitter")
    def test_loads_publication_crosswalk_proposals(self, emitter_class):
        emitter = Mock()
        emitter_class.return_value = emitter
        output = PublicationJsonLdCrosswalk().crosswalk(
            {"@id": "HEWRES:laserai_123", "title": "Heat and health"}
        )

        emitted_count = DataHubJsonLoader().load(output, DataHubConfig())

        self.assertGreater(emitted_count, 0)
        self.assertEqual(emitter.emit_mcps.call_count, 1)
        self.assertEqual(
            emitter.emit_mcps.call_args.args[0][0].entityUrn,
            PublicationJsonLdCrosswalkTests._dataset_urn("HEWRES:laserai_123"),
        )
        emitter.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()

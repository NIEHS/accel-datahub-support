import tempfile
import unittest
from pathlib import Path

from accel_datahub.linkml_entities import (
    linkml_to_datahub,
    load_linkml_schema,
)


class LinkMLEntitiesTests(unittest.TestCase):
    def test_maps_modules_classes_and_inherited_slots_to_entities(self) -> None:
        source = {
            "id": "https://w3id.org/hew/schema",
            "name": "hew",
            "title": "Health and Extreme Weather",
            "description": "HEW catalog",
            "version": "2.0.0",
            "_documents": {
                Path("/tmp/hew.yaml"): {
                    "name": "hew",
                    "title": "Health and Extreme Weather",
                },
                Path("/tmp/modules/core.yaml"): {
                    "name": "hew_core",
                    "title": "HEW core",
                    "description": "Shared resources",
                    "classes": {
                        "HEWResource": {
                            "abstract": True,
                            "description": "A cataloged resource.",
                            "slots": ["title", "description", "resource_type"],
                        },
                        "DatasetResource": {
                            "is_a": "HEWResource",
                            "description": "A HEW dataset.",
                            "slots": ["data_dictionary"],
                        },
                    },
                },
            },
            "classes": {
                "HEWResource": {
                    "abstract": True,
                    "description": "A cataloged resource.",
                    "slots": ["title", "description", "resource_type"],
                },
                "DatasetResource": {
                    "is_a": "HEWResource",
                    "description": "A HEW dataset.",
                    "slots": ["data_dictionary"],
                },
            },
            "slots": {
                "title": {"range": "string", "required": True, "description": "Title"},
                "description": {"range": "string"},
                "resource_type": {"range": "ResourceTypeEnum"},
                "data_dictionary": {"range": "DataDictionary"},
            },
            "types": {},
            "enums": {
                "ResourceTypeEnum": {
                    "description": "Kind of HEW resource.",
                    "permissible_values": {
                        "dataset": {"description": "A dataset resource."},
                        "publication": None,
                    },
                }
            },
        }

        mcps = linkml_to_datahub(source)["mcps"]
        dataset_urn = (
            "urn:li:dataset:(urn:li:dataPlatform:linkml,hew.DatasetResource,PROD)"
        )
        proposals = [
            proposal for proposal in mcps if proposal.entityUrn == dataset_urn
        ]

        self.assertTrue(proposals)
        schema = next(
            proposal.aspect
            for proposal in proposals
            if proposal.aspectName == "schemaMetadata"
        )
        self.assertEqual(
            [field.fieldPath for field in schema.fields],
            ["title", "description", "resource_type", "data_dictionary"],
        )
        resource_type_field = next(
            field for field in schema.fields if field.fieldPath == "resource_type"
        )
        self.assertEqual(
            [term.urn for term in resource_type_field.glossaryTerms.terms],
            [
                "urn:li:glossaryTerm:hew-resourcetypeenum-dataset",
                "urn:li:glossaryTerm:hew-resourcetypeenum-publication",
            ],
        )
        glossary_node = next(
            proposal
            for proposal in mcps
            if proposal.entityUrn == "urn:li:glossaryNode:hew-resourcetypeenum"
            and proposal.aspectName == "glossaryNodeInfo"
        )
        self.assertEqual(glossary_node.aspect.name, "ResourceTypeEnum")
        dataset_term = next(
            proposal
            for proposal in mcps
            if proposal.entityUrn
            == "urn:li:glossaryTerm:hew-resourcetypeenum-dataset"
            and proposal.aspectName == "glossaryTermInfo"
        )
        self.assertEqual(dataset_term.aspect.parentNode, glossary_node.entityUrn)
        self.assertTrue(
            any(
                proposal.aspectName == "domains"
                for proposal in proposals
            )
        )

    def test_processes_all_module_files_from_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            schema_dir = root / "schema"
            modules_dir = schema_dir / "modules"
            modules_dir.mkdir(parents=True)
            (schema_dir / "hew.yaml").write_text(
                "id: https://example.org/schema\n"
                "name: hew\n"
                "title: HEW Schema\n"
                "imports:\n  - modules/core\n",
                encoding="utf-8",
            )
            (modules_dir / "core.yaml").write_text(
                "id: https://example.org/core\n"
                "name: core\n"
                "classes:\n  Entity:\n    description: An entity.\n",
                encoding="utf-8",
            )
            (modules_dir / "unimported.yaml").write_text(
                "id: https://example.org/unimported\n"
                "name: unimported\n"
                "classes:\n  ExtraEntity:\n    description: An unimported entity.\n",
                encoding="utf-8",
            )

            source = load_linkml_schema(modules_dir)

        self.assertIn("Entity", source["classes"])
        self.assertIn("ExtraEntity", source["classes"])
        self.assertEqual(source["id"], "https://example.org/schema")
        self.assertEqual(len(source["_module_paths"]), 2)


if __name__ == "__main__":
    unittest.main()

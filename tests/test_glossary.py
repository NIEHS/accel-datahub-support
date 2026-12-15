import unittest

from accel_datahub.glossary import measures_to_glossary


class MeasuresToGlossaryTests(unittest.TestCase):
    def test_builds_nested_glossary_nodes_and_places_terms(self) -> None:
        glossary = measures_to_glossary(
            {
                "classes": {
                    "Category": {"abstract": True},
                    "Health": {
                        "is_a": "Category",
                        "description": "Root domain for Health",
                    },
                    "HealthData": {
                        "is_a": "Health",
                        "description": "Subcategory: Health Data",
                    },
                },
                "enums": {
                    "HEWMeasuresTerm": {
                        "permissible_values": {
                            "HEWM:0000003": {
                                "title": "Claims Data",
                                "description": "administrative claims, healthcare",
                                "annotations": {"taxonomy_parent": "HealthData"},
                            }
                        }
                    }
                },
            }
        )

        self.assertEqual(glossary["nodes"][0]["name"], "Health")
        child = glossary["nodes"][0]["nodes"][0]
        self.assertEqual(child["name"], "Health Data")
        self.assertEqual(
            child["terms"],
            [
                {
                    "name": "Claims Data",
                    "description": "administrative claims, healthcare",
                }
            ],
        )

    def test_rejects_terms_with_unknown_parent(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown taxonomy_parent"):
            measures_to_glossary(
                {
                    "classes": {"Health": {}},
                    "enums": {
                        "HEWMeasuresTerm": {
                            "permissible_values": {
                                "HEWM:0000003": {
                                    "title": "Claims Data",
                                    "annotations": {"taxonomy_parent": "Missing"},
                                }
                            }
                        }
                    },
                }
            )


if __name__ == "__main__":
    unittest.main()

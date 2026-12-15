import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from accel_datahub.config import DataHubConfig
from accel_datahub.loader import load_glossary


class LoadGlossaryTests(unittest.TestCase):
    @patch("datahub.ingestion.run.pipeline.Pipeline.create")
    def test_runs_glossary_pipeline_with_configured_datahub(self, create_pipeline):
        pipeline = Mock()
        create_pipeline.return_value = pipeline
        config = DataHubConfig(
            server="https://datahub.example.com/gms", token="test-token"
        )

        with TemporaryDirectory() as temp_dir:
            glossary_path = Path(temp_dir) / "business-glossary.yml"
            glossary_path.touch()
            load_glossary(glossary_path, config)

        create_pipeline.assert_called_once_with(
            {
                "source": {
                    "type": "datahub-business-glossary",
                    "config": {"file": str(glossary_path)},
                },
                "sink": {
                    "type": "datahub-rest",
                    "config": {
                        "server": "https://datahub.example.com/gms",
                        "disable_ssl_verification": False,
                        "token": "test-token",
                    },
                },
            }
        )
        pipeline.run.assert_called_once_with()
        pipeline.raise_from_status.assert_called_once_with()

    @patch("datahub.ingestion.run.pipeline.Pipeline.create")
    def test_loads_yaml_files_in_directory_in_sorted_order(self, create_pipeline):
        first_pipeline = Mock()
        second_pipeline = Mock()
        create_pipeline.side_effect = [first_pipeline, second_pipeline]
        config = DataHubConfig(server="http://datahub.example.com:8080")

        with TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            (directory / "z-glossary.yaml").touch()
            (directory / "a-glossary.yml").touch()
            (directory / "ignore.txt").touch()
            (directory / "nested").mkdir()

            load_glossary(directory, config)

            self.assertEqual(
                create_pipeline.call_args_list,
                [
                    call(
                        {
                            "source": {
                                "type": "datahub-business-glossary",
                                "config": {"file": str(directory / "a-glossary.yml")},
                            },
                            "sink": {
                                "type": "datahub-rest",
                                "config": {
                                    "server": "http://datahub.example.com:8080",
                                    "disable_ssl_verification": False,
                                },
                            },
                        }
                    ),
                    call(
                        {
                            "source": {
                                "type": "datahub-business-glossary",
                                "config": {"file": str(directory / "z-glossary.yaml")},
                            },
                            "sink": {
                                "type": "datahub-rest",
                                "config": {
                                    "server": "http://datahub.example.com:8080",
                                    "disable_ssl_verification": False,
                                },
                            },
                        }
                    ),
                ],
            )

        first_pipeline.run.assert_called_once_with()
        first_pipeline.raise_from_status.assert_called_once_with()
        second_pipeline.run.assert_called_once_with()
        second_pipeline.raise_from_status.assert_called_once_with()

    @patch("datahub.ingestion.run.pipeline.Pipeline.create")
    def test_directory_without_yaml_files_fails(self, create_pipeline):
        with TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "No YAML files found"):
                load_glossary(temp_dir, DataHubConfig())

        create_pipeline.assert_not_called()


if __name__ == "__main__":
    unittest.main()

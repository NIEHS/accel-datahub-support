import unittest
from unittest.mock import Mock, patch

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

        load_glossary("business-glossary.yml", config)

        create_pipeline.assert_called_once_with(
            {
                "source": {
                    "type": "datahub-business-glossary",
                    "config": {"file": "business-glossary.yml"},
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


if __name__ == "__main__":
    unittest.main()

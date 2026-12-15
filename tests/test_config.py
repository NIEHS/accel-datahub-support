import os
import unittest
from unittest.mock import patch

from accel_datahub.config import DataHubConfig


class DataHubConfigTests(unittest.TestCase):
    def test_environment_overrides_connection_properties(self) -> None:
        with patch.dict(
            os.environ,
            {
                "DATAHUB_GMS_URL": "https://datahub.example.com/gms",
                "DATAHUB_GMS_TOKEN": "environment-token",
                "DATAHUB_CA_CERTIFICATE_PATH": "/certs/ca.pem",
                "DATAHUB_CLIENT_CERTIFICATE_PATH": "/certs/client.pem",
                "DATAHUB_CLIENT_KEY_PATH": "/certs/client.key",
                "DATAHUB_DISABLE_SSL_VERIFICATION": "false",
            },
            clear=True,
        ):
            config = DataHubConfig(
                server="http://configured.example.com",
                token="configured-token",
                disable_ssl_verification=True,
            )

        self.assertEqual(config.server, "https://datahub.example.com/gms")
        self.assertEqual(config.token, "environment-token")
        self.assertEqual(config.ca_certificate_path, "/certs/ca.pem")
        self.assertEqual(config.client_certificate_path, "/certs/client.pem")
        self.assertEqual(config.client_key_path, "/certs/client.key")
        self.assertFalse(config.disable_ssl_verification)

    def test_invalid_ssl_environment_value_is_rejected(self) -> None:
        with patch.dict(
            os.environ, {"DATAHUB_DISABLE_SSL_VERIFICATION": "sometimes"}, clear=True
        ):
            with self.assertRaisesRegex(ValueError, "must be a boolean"):
                DataHubConfig()

    def test_sink_config_omits_unset_credentials(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            config = DataHubConfig(server="http://localhost:8080")

        self.assertEqual(
            config.to_sink_config(),
            {
                "server": "http://localhost:8080",
                "disable_ssl_verification": False,
            },
        )

    def test_requires_client_certificate_and_key_together(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "must be configured together"):
                DataHubConfig(client_certificate_path="/certs/client.pem")


if __name__ == "__main__":
    unittest.main()

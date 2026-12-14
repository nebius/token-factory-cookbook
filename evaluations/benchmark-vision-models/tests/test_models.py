"""Exercise catalog discovery and planning without an account or network."""

import io
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from unittest.mock import patch

import models

CATALOG = [
    {
        "type": "text2text",
        "status": "active",
        "flavors": [
            {"model_id": "demo/text", "use_cases": ["text"]},
            {
                "model_id": "demo/v",
                "use_cases": ["image"],
                "input_price_per_million_tokens": 1,
                "output_price_per_million_tokens": 2,
            },
            {"model_id": "demo/old", "deprecated": True},
        ],
    }
]


class PlanTest(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(set(models.candidates(CATALOG, True, None)), {"demo/v"})
        self.assertEqual(
            set(models.candidates(CATALOG, False, None)), {"demo/v", "demo/text"}
        )
        with self.assertRaises(SystemExit):
            models.candidates(CATALOG, True, {"demo/text"})

    def test_rates(self):
        self.assertIsNone(models.estimate((None, 1), 2, 100, 50))
        self.assertEqual(models.estimate((1, 2), 2, 100, 50), Decimal("0.0004"))

    def test_account_key_only_sent_to_api(self):
        seen = []

        def respond(host, path, key=None):
            seen.append((host, path, key))
            return {"data": [{"id": "demo/v"}]} if key else CATALOG

        output = io.StringIO()
        with (
            patch.dict(models.os.environ, {"NEBIUS_API_KEY": "test-only"}),
            patch("sys.argv", ["models.py", "--account"]),
            patch.object(models, "get", respond),
            redirect_stdout(output),
        ):
            models.main()
        self.assertEqual(
            seen,
            [
                ("api.tokenfactory.nebius.com", "/v1/models", "test-only"),
                ("tokenfactory.nebius.com", "/api/public/models_info", None),
            ],
        )
        self.assertNotIn("test-only", output.getvalue())
        self.assertNotIn("demo/text", output.getvalue())


if __name__ == "__main__":
    unittest.main()

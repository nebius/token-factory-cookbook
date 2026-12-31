"""Table maths and model filtering with fakes. No key, no network, no dataset."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import leaderboard  # noqa: E402


def row(i: int, category: str, language: str, correct: bool, **extra) -> dict:
    return {
        "id": f"r{i}", "category": category, "language": language, "correct": correct,
        "malformed": False, "finish_reason": "tool_calls", "seconds": 1.0,
        "prompt_tokens": 1000, "completion_tokens": 100, **extra,
    }


class SummarizeTest(unittest.TestCase):
    def test_scores_cells_and_cost(self) -> None:
        rows = [
            row(1, "single", "en", True),
            row(2, "single", "de", False),
            row(3, "multi", "en", True, seconds=3.0),
            row(4, "multi", "en", False, finish_reason="length"),
        ]
        price = {"input_per_m": 1.0, "output_per_m": 10.0, "reasoning": True, "vision": False}
        board = leaderboard.summarize("lab/model", rows, price, expected=4)
        self.assertEqual(board["exact"], 0.5)
        self.assertEqual(board["categories"], {"single": 0.5, "multi": 0.5})
        self.assertEqual(board["cells"]["multi"]["en"], [2, 1])
        self.assertEqual(board["truncated"], 1)
        self.assertAlmostEqual(board["cost_usd"], 4000 / 1e6 * 1.0 + 400 / 1e6 * 10.0)

    def test_no_price_means_no_cost(self) -> None:
        board = leaderboard.summarize("lab/model", [row(1, "single", "en", True)], None, expected=1)
        self.assertIsNone(board["cost_usd"])


class LiveModelsTest(unittest.TestCase):
    def test_keeps_only_serverless_text_models_with_tools(self) -> None:
        def model(model_id, modality="text->text", features=("tools",), prompt="0.000001"):
            return {
                "id": model_id,
                "architecture": {"modality": modality},
                "supported_features": list(features),
                "pricing": {"prompt": prompt, "completion": "0.000002"},
            }

        payload = {
            "data": [
                model("lab/tools-b", prompt="0.000002"),
                model("lab/tools-a", modality="text+image->text", features=("tools", "reasoning")),
                model("lab/no-tools", features=("json_mode",)),
                model("lab/embedding", modality="text->embedding"),
                model("dedicated/lab/tools"),
            ]
        }
        response = mock.Mock(json=lambda: payload, raise_for_status=lambda: None)
        with mock.patch.dict(os.environ, {"NEBIUS_API_KEY": "test"}), \
                mock.patch.object(leaderboard, "load_env"), \
                mock.patch.object(leaderboard.httpx, "get", return_value=response):
            models = leaderboard.live_models()
        self.assertEqual([m["id"] for m in models], ["lab/tools-a", "lab/tools-b"])
        self.assertAlmostEqual(models[0]["input_per_m"], 1.0)
        self.assertTrue(models[0]["vision"] and models[0]["reasoning"])


class RecordedResultsTest(unittest.TestCase):
    def test_recorded_file_is_consistent(self) -> None:
        folder = Path(__file__).resolve().parents[1] / "recorded"
        for path in folder.glob("leaderboard-*.json"):
            for board in json.loads(path.read_text()):
                with self.subTest(model=board["model"]):
                    n = sum(c[0] for langs in board["cells"].values() for c in langs.values())
                    ok = sum(c[1] for langs in board["cells"].values() for c in langs.values())
                    self.assertEqual(n, board["scored"])
                    self.assertAlmostEqual(ok / n, board["exact"])


class SavePrices(unittest.TestCase):
    def test_a_later_model_does_not_change_earlier_prices(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(leaderboard, "ROOT", Path(folder)):
            leaderboard.save_prices("full", [{"id": "a/one", "input_per_m": 1.0}])
            leaderboard.save_prices("full", [{"id": "a/one", "input_per_m": 9.0}, {"id": "b/two", "input_per_m": 2.0}])
            prices = json.loads((Path(folder) / "results/full/prices.json").read_text())
        self.assertEqual(prices["a/one"]["input_per_m"], 1.0)
        self.assertEqual(prices["b/two"]["input_per_m"], 2.0)
        self.assertIn("tested", prices["a/one"])


if __name__ == "__main__":
    unittest.main()

"""Offline checks for the Token Factory training workflow. No cloud requests."""

from contextlib import chdir, redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from requests import Response

import train
import prepare
from field_checks import field_dataset, checks
from cases import cases


class PreparationTest(unittest.TestCase):
    def test_mask_only_supervises_the_expected_answer(self):
        class TestTokenizer:
            def apply_chat_template(self, messages, **options):
                self.messages = messages
                self.options = options
                return {"input_ids": [7, 12, 22]}

            def encode(self, text, add_special_tokens):
                if add_special_tokens:
                    raise AssertionError("Single-token label required.")
                return [ord(text) - 33]

        tok = TestTokenizer()
        for answer, token in (("A", 32), ("B", 33), ("E", 36)):
            row = prepare.training_row(tok, "question", answer)
            self.assertEqual(tok.messages, [{"role": "user", "content": "question"}])
            self.assertEqual(tok.options, dict(tokenize=True, add_generation_prompt=True, enable_thinking=False))
            self.assertEqual(row["input_ids"], [7, 12, 22, token])
            self.assertEqual(row["labels"], [-100, -100, -100, token])
            self.assertEqual(row["attention_mask"], [1, 1, 1, 1])
        with self.assertRaises(ValueError):
            prepare.training_row(tok, "question", "D")

    def test_partitions_have_distinct_prompts(self):
        seen = set()
        for name in ("train", "valid"):
            pairs = field_dataset(name)
            prompts = {q for q, _ in pairs}
            self.assertEqual(len(prompts), 3456 if name == "train" else 480)
            self.assertEqual({a for _, a in pairs}, {"A", "B", "E"})
            self.assertTrue(seen.isdisjoint(prompts))
            seen.update(prompts)
        unseen = {q for case in cases("reserve") for q in checks(case.prompt())}
        self.assertEqual(len(unseen), 90)
        self.assertTrue(seen.isdisjoint(unseen))

    def test_unexpected_rows_never_replace_valid_outputs(self):
        with TemporaryDirectory() as tmp, chdir(tmp):
            Path("data").mkdir()
            path = Path("data/train.jsonl")
            path.write_text("original")
            with patch("prepare.tokenizer"), patch("prepare.field_dataset", return_value=[]):
                with self.assertRaisesRegex(ValueError, "size"):
                    prepare.prepare()
            self.assertEqual(path.read_text(), "original")


class CheckpointTransportTest(unittest.TestCase):
    @staticmethod
    def redirect(url):
        response = Response()
        response.status_code = 307
        response.headers["Location"] = url
        response._content_consumed = True
        return response

    @patch.dict(os.environ, NEBIUS_API_KEY="dummy")
    @patch("train.requests.request")
    @patch("train.requests.get")
    def test_storage_request_never_receives_project_credentials(self, download, send):
        location = "https://storage.example.com:443/weights?signature=example"
        send.return_value = self.redirect(location)
        response = download.return_value.__enter__.return_value
        response.status_code = 200
        response.content = b"weights"
        self.assertEqual(train.request("files/file-test/content", size=7), b"weights")
        self.assertIn("Authorization", send.call_args.kwargs["headers"])
        self.assertFalse(send.call_args.kwargs["allow_redirects"])
        download.assert_called_once_with(location, allow_redirects=False, timeout=180)

    @patch.dict(os.environ, NEBIUS_API_KEY="dummy")
    @patch("train.requests.request")
    @patch("train.requests.get")
    def test_invalid_download_redirects_and_api_redirects_are_blocked(self, download, send):
        for location in ("http://storage.example.com/?sig=x", "https://storage.example.com/a",
                         "https://user@storage.example.com/a?sig=x"):
            send.return_value = self.redirect(location)
            with self.assertRaises(ValueError):
                train.request("files/file-test/content", size=7)
        send.return_value = self.redirect("https://storage.example.com/?signature=example")
        with self.assertRaises(ValueError):
            train.request("operations", {"type": "finetuning"})
        self.assertEqual(send.call_count, 4)
        download.assert_not_called()


class TrainingTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(TemporaryDirectory())))
        self.enterContext(redirect_stdout(StringIO()))
        self.api = self.enterContext(patch.object(train, "request"))

    def test_submit_requires_explicit_consent(self):
        with patch("sys.argv", ["train.py", "submit"]), redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit) as caught:
                train.main()
        self.assertEqual(caught.exception.code, 2)
        self.api.assert_not_called()

    def test_wrong_data_prevents_upload(self):
        Path("data").mkdir()
        Path("data/train.jsonl").write_bytes(b"{}\n")
        with self.assertRaisesRegex(ValueError, "checksum|Unexpected"):
            train.submit()
        self.api.assert_not_called()

    @patch.dict(train.ROWS, train=2601)
    def test_pretokenized_columns_and_chunks(self):
        self.api.side_effect = [
            {"id": "upload"},
            {"upload_part_info": {"id": "first", "status": "SUCCESS"}},
            {"upload_part_info": {"id": "second", "status": "SUCCESS"}},
            {},
            {"upload_info": {"status": "COMPLETED", "dataset": {"id": "test"}}},
            {"name": "sample", "schema": train.SCHEMA, "current_version_summary": {"row_count": 2601},
             "current_version": "v1", "status": "READY"},
        ]
        rows = [b"{}\n"] * 2601
        ref = train.upload("sample", "train", rows)
        self.assertEqual(self.api.call_args_list[1].args[1], b"".join(rows[:2600]))
        self.assertEqual(self.api.call_args_list[2].args[1], rows[-1])
        self.assertEqual(self.api.call_args_list[3].args[1], {"part_ids": ["first", "second"]})
        self.assertEqual(ref["mapping"]["type"], "pretokenized")
        for col in ("input_ids", "labels", "attention_mask"):
            self.assertEqual(ref["mapping"][col], {"type": "column", "name": col})

    def test_timeout_does_not_submit_twice(self):
        self.api.side_effect = TimeoutError()
        with patch.dict(os.environ, NEBIUS_API_KEY="test"), patch.object(
            train, "inputs", return_value={"train": [], "validation": []}
        ), patch.object(train, "upload", side_effect=[{"id": "train"}, {"id": "validation"}]):
            with self.assertRaises(TimeoutError):
                train.submit()
            with self.assertRaisesRegex(ValueError, "previous job"):
                train.submit()
        self.api.assert_called_once()
        url, job = self.api.call_args.args
        self.assertEqual(url, "operations")
        self.assertEqual(job["src"], [{"id": "train"}, {"id": "validation"}])
        self.assertEqual(job["params"]["model_name"], "Qwen/Qwen3-1.7B")
        hp = job["params"]["method"]["supervised"]["hyperparameters"]
        self.assertEqual((hp["n_epochs"], hp["lora_r"], hp["lora_alpha"]), (14, 32, 64))

    def test_export_only_final_adapter(self):
        job = {"id": "ftjob-local", "status": "succeeded", "params": {
            "total_steps": 112, "trained_steps": 112, "model_name": train.MODEL}}
        checkpoint = {"fine_tuning_job_id": job["id"], "step_number": 112,
                      "result_files": ["file-other", "file-config", "file-weights"]}
        cfg = json.dumps({"peft_type": "LORA", "base_model_name_or_path": train.MODEL,
                          "r": 32, "lora_alpha": 64}).encode()
        self.api.side_effect = [
            job, {"data": [checkpoint, {"step_number": 25}]},
            {"filename": "other.bin"},
            {"filename": "weights/adapter_config.json", "bytes": len(cfg)}, cfg,
            {"filename": "adapter_model.safetensors", "bytes": 7}, b"weights",
        ]
        train.export(train.status(job["id"]))
        receipt = json.loads(Path("adapter/provenance.json").read_text())
        self.assertEqual(receipt["step"], 112)
        self.assertEqual(receipt["adapter"], hashlib.sha256(b"weights").hexdigest())
        self.assertEqual(receipt["config"], hashlib.sha256(cfg).hexdigest())
        self.assertFalse(Path("adapter/other.bin").exists())
        with self.assertRaisesRegex(ValueError, "existing"):
            train.export(job)

    def test_unfinished_job_and_partial_checkpoint(self):
        with self.assertRaisesRegex(ValueError, "successful"):
            train.export({"status": "running"})
        self.api.return_value = {"data": [{"fine_tuning_job_id": "test", "step_number": 1}]}
        with self.assertRaisesRegex(ValueError, "final"):
            train.export({"status": "succeeded", "id": "test",
                          "params": {"trained_steps": 2, "total_steps": 2}})
        self.assertFalse(train.ADAPTER.exists())


if __name__ == "__main__":
    unittest.main()

"""Offline protocol tests. No keys, downloads, model packages or paid operations."""

import base64
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

import sandbox as sb


def event(index, text):
    data = {"encoding": "base64", "value": base64.b64encode(text).decode()}
    return b"data:" + json.dumps(dict(id=index, type="stdout", spid=1, data=data)).encode()


def response(data):
    obj = MagicMock(status_code=200)
    obj.json.return_value = data
    return obj


def msg(**args):
    return dict(meter={"cpu_seconds": 1, "wall_seconds": 2, "peak_kib": 4}, **args)


class SandboxTests(unittest.TestCase):
    def test_build_requires_consent(self):
        with patch("sys.argv", ["sandbox.py", "build"]), patch("sys.stderr", io.StringIO()), \
                patch.object(sb, "connect") as connect, self.assertRaises(SystemExit):
            sb.main()
        connect.assert_not_called()

    def test_build_is_resumable(self):
        base, op, image = (str(uuid4()) for _ in range(3))
        session = Mock(headers={"Project": "example"})
        images = [{"tag": "python:3.12", "operation_uuid": op, "uuid": "ignore"},
                  {"tag": "python:3.12", "operation_uuid": None, "uuid": base}]
        status = {"status": "SUCCESS", "result_image_uuid": image,
                  "metadata": {"result": {"state": {"exit_code": 0}}}}
        session.request.side_effect = [response({"images": images}), response({"uuid": op}),
                                       response(status), response({"uuid": image})]
        with patch.object(sb, "CACHE") as cache, redirect_stdout(io.StringIO()):
            cache.exists.side_effect = [False, True]
            sb.build(session)
            cache.read_text.return_value = cache.write_text.call_args.args[0]
            sb.build(session)
            self.assertEqual(json.loads(cache.read_text())["image"], image)
        self.assertEqual(session.request.call_count, 4)
        self.assertEqual(session.request.call_args_list[1].kwargs["json"]["image"], base)
        self.assertNotIn("NEBIUS_API_KEY", sb.BUILD)
        self.assertIn(sb.REVISION, sb.BUILD)
        for digest in sb.HASHES.values():
            self.assertIn(digest, sb.BUILD)
        compile(sb.BUILD.split("<<'SCRIPT'\n")[1].split("\nSCRIPT")[0], "build", "exec")

    def test_guest_compiles_without_host_secrets(self):
        for tuned in (True, False):
            code = sb.program(tuned)
            self.assertNotIn("NEBIUS_API_KEY", code)
            self.assertNotIn("train.jsonl", code)
            ns = {}
            exec(code.rsplit("\nguest(", 1)[0], ns)
            self.assertEqual(ns["HASHES"], sb.HASHES)
            self.assertEqual(ns["pad"]([[2], [3, 4]], 0), ([[0, 2], [3, 4]], [[0, 1], [1, 1]]))
            compile(code, "guest", "exec")

    def test_chat_template_and_context_limit(self):
        tok = Mock()
        for encoded in ([2, 3], {"input_ids": [2, 3]}):
            tok.apply_chat_template.return_value = encoded
            self.assertEqual(sb.tokenize(tok, "question"), [2, 3])
            tok.apply_chat_template.assert_called_with(
                [{"role": "user", "content": "question"}],
                tokenize=True, add_generation_prompt=True, enable_thinking=False)
        for invalid in ([], [1] * 8192):
            tok.apply_chat_template.return_value = invalid
            with self.assertRaisesRegex(ValueError, "context"):
                sb.tokenize(tok, "question")

    def test_corrupt_adapter_never_uploaded(self):
        config = dict(base_model_name_or_path="Qwen/Qwen3-1.7B", peft_type="LORA", r=32,
                      lora_alpha=64, target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                                                     "up_proj", "down_proj", "gate_proj"])
        files = {name: MagicMock() for name in
                 ["provenance.json", "adapter_config.json", "adapter_model.safetensors"]}
        files["provenance.json"].read_text.return_value = json.dumps(
            dict(job="ftjob-example", step=112, config="config", adapter="adapter"))
        files["adapter_config.json"].read_text.return_value = json.dumps(config)
        with patch.object(sb, "ADAPTER") as folder, patch.object(sb, "digest") as digest:
            folder.__truediv__.side_effect = files.__getitem__
            digest.side_effect = ["adapter", "config", "modified"]
            sb.verify_adapter(folder)
            session = Mock()
            with self.assertRaisesRegex(ValueError, "checksum"):
                sb.mounts(session)
            session.request.assert_not_called()

    def test_split_records_and_duplicate_events(self):
        stream = MagicMock()
        stream.__enter__.return_value.iter_lines.return_value = [
            event(1, b'{"id":'), event(1, b'{"id":'), event(2, b'123}\n{"id":456}\n')]
        with patch.object(sb, "api", return_value=stream):
            records = sb.messages(None, "operations/example")
            self.assertEqual(next(records), {"id": 123})
            self.assertEqual(next(records), {"id": 456})
            records.close()

    def test_warm_session_only_accepts_blind_inputs(self):
        questions = ["amount", "until", "guests"]
        for tuned in (True, False):
            session = Mock()
            records = [msg(ready=True, tuned=tuned)]
            records.extend(msg(req=i, text="ABE", input_tokens=30) for i in (1, 2))
            with patch.object(sb, "connect", return_value=session), \
                    patch.object(sb, "image_state", return_value={"image": str(uuid4())}), \
                    patch.object(sb, "launch", return_value=str(uuid4())) as launch, \
                    patch.object(sb, "mounts", return_value={"adapter": {}}) as mounts, \
                    patch.object(sb, "messages", return_value=(v for v in records)), \
                    patch.object(sb.Reader, "send") as send:
                with sb.Reader(tuned=tuned) as reader:
                    for rows in (["a", "b", ""], [1, 2, 3], questions[:2], questions + ["label"]):
                        with self.assertRaises(ValueError):
                            reader.predict(rows)
                    send.assert_not_called()
                    for _ in range(2):
                        self.assertEqual(reader.predict(questions)["text"], "ABE")
                launch.assert_called_once()
                spec = launch.call_args.args[1]
                self.assertTrue(spec["disposable"])
                self.assertFalse(spec["networking"]["enabled"])
                self.assertEqual("files" in spec, tuned)
                self.assertEqual(mounts.called, tuned)
                self.assertEqual(json.loads(send.call_args_list[0].args[0]), {"req": 1, "questions": questions})
                send.assert_called_with("", close=True)
                session.close.assert_called_once()

    def test_unverified_reply_cannot_pass(self):
        bad = [{"req": 2}, {"text": "AAC"}, {"text": "AA"}, {"text": None},
               {"input_tokens": -1}, {"input_tokens": True}, {"input_tokens": 24576}]
        for invalid in bad:
            reader = sb.Reader()
            reader.sequence = 0
            reader.send = Mock()
            reader.receive = Mock(return_value={"req": 1, "text": "AAA", "input_tokens": 18, **invalid})
            with self.assertRaisesRegex(ValueError, "Invalid field decisions"):
                reader.predict(["amount", "until", "guests"])
            reader.send.assert_called_once()


if __name__ == "__main__":
    unittest.main()

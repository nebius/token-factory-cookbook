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
        self.assertIn(sb.BASE_SHA, sb.BUILD)

    def test_guest_compiles_without_host_secrets(self):
        for tuned in (True, False):
            code = sb.program(tuned)
            self.assertNotIn("NEBIUS_API_KEY", code)
            self.assertNotIn("scans.jsonl", code)
            ns = {}
            exec(code.rsplit("\nguest(", 1)[0], ns)
            self.assertEqual(ns["encode"](list(range(16))), sb.encode(list(range(16))))
            compile(code, "guest", "exec")

    def test_corrupt_adapter_never_uploaded(self):
        config = dict(base_model_name_or_path="Qwen/Qwen3-0.6B", peft_type="LORA", r=64,
                      lora_alpha=128)
        files = {name: MagicMock() for name in
                 ["provenance.json", "adapter_config.json", "adapter_model.safetensors"]}
        files["provenance.json"].read_text.return_value = json.dumps(
            dict(job="ftjob-example", step=896, config="config", adapter="adapter"))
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
        row = {"id": "A001", "x": list(range(16))}
        for tuned in (True, False):
            session = Mock()
            records = [msg(ready=True, tuned=tuned)]
            records.extend(msg(req=i, predictions={"A001": "W"}) for i in (1, 2))
            with patch.object(sb, "connect", return_value=session), \
                    patch.object(sb, "image_state", return_value={"image": str(uuid4())}), \
                    patch.object(sb, "launch", return_value=str(uuid4())) as launch, \
                    patch.object(sb, "mounts", return_value={"adapter": {}}) as mounts, \
                    patch.object(sb, "messages", return_value=(v for v in records)), \
                    patch.object(sb.Reader, "send") as send:
                with sb.Reader(tuned=tuned) as reader:
                    for rows in ([dict(row, label="W")], [row, row], [dict(row, x=[1])], []):
                        with self.assertRaises(ValueError):
                            reader.predict(rows)
                    send.assert_not_called()
                    for _ in range(2):
                        self.assertEqual(reader.predict([row])["predictions"], {"A001": "W"})
                launch.assert_called_once()
                spec = launch.call_args.args[1]
                self.assertTrue(spec["disposable"])
                self.assertFalse(spec["networking"]["enabled"])
                self.assertEqual("files" in spec, tuned)
                self.assertEqual(mounts.called, tuned)
                self.assertEqual(json.loads(send.call_args_list[0].args[0])["rows"], [row])
                send.assert_called_with("", close=True)
                session.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()

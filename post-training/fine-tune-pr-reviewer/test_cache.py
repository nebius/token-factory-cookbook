"""Simulate old, missing and inaccessible images without starting a real sandbox."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import requests
import sandbox as sb


def resp(status, data):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(data).encode()
    response._content_consumed = True
    return response


class CacheChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / ".sandbox.json"
        self.enterContext(patch.object(sb, "CACHE", self.path))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.session = Mock(headers={"Project": "example"})
        self.image = str(uuid4())
        self.old = {"project": "example", "image": self.image, "build": str(uuid4())}
        self.path.write_text(json.dumps(self.old))

    def test_stale_build_not_reused(self):
        self.session.request.return_value = resp(404, {"error": "Image not found"})
        with self.assertRaisesRegex(RuntimeError, "--replace-missing"):
            sb.build(self.session)
        self.assertEqual(self.session.request.call_count, 1)
        self.assertEqual(self.session.request.call_args.args, ("GET", sb.URL + "inspect/" + self.image + "/"))
        self.assertEqual(json.loads(self.path.read_text()), self.old)

    def test_live_reader_stops_before_upload_or_launch(self):
        self.session.request.return_value = resp(404, {"error": "Image not found"})
        with patch.object(sb, "connect", return_value=self.session), \
                patch.object(sb, "mounts") as mount, patch.object(sb, "launch") as launch:
            with self.assertRaisesRegex(RuntimeError, "--replace-missing"):
                with sb.Reader(tuned=True):
                    self.fail("An unavailable image must not start a session")
            mount.assert_not_called()
            launch.assert_not_called()

    def test_other_projects_never_use_cached_build(self):
        self.session.headers["Project"] = "different"
        with self.assertRaisesRegex(ValueError, "another project"):
            sb.build(self.session)
        self.session.request.assert_not_called()

    def test_interrupted_build_404_keeps_the_receipt(self):
        del self.old["image"]
        self.path.write_text(json.dumps(self.old))
        self.session.request.return_value = resp(404, {"error": "Operation not found"})
        with self.assertRaisesRegex(RuntimeError, "--replace-missing"):
            sb.build(self.session)
        self.assertEqual(json.loads(self.path.read_text()), self.old)

    def test_replacement_requires_explicit_cost_confirmation(self):
        with patch("sys.argv", ["sandbox.py", "build", "--replace-missing"]), \
                patch("sys.stderr", io.StringIO()), patch.object(sb, "connect") as connect, \
                self.assertRaises(SystemExit):
            sb.main()
        connect.assert_not_called()

    def test_replace_only_after_confirmed_absence(self):
        for code in (403, 429, 500, 503):
            self.session.request.reset_mock()
            self.session.request.return_value = resp(code, {"error": "Access problem"})
            with self.assertRaises(requests.HTTPError):
                sb.build(self.session, replace_missing=True)
            self.assertEqual(self.session.request.call_count, 1)
            self.assertEqual(json.loads(self.path.read_text()), self.old)

    def test_replace_never_rebuilds_valid_image(self):
        self.session.request.return_value = resp(200, {"uuid": self.image})
        sb.build(self.session, replace_missing=True)
        self.assertEqual(self.session.request.call_count, 1)
        self.assertEqual(self.session.request.call_args.args[0], "GET")
        self.assertEqual(json.loads(self.path.read_text()), self.old)

    def test_missing_image_replaced_once(self):
        base, op, image = (str(uuid4()) for _ in range(3))
        images = [{"tag": "python:3.12", "operation_uuid": None, "uuid": base}]
        status = {"status": "SUCCESS", "result_image_uuid": image,
                  "metadata": {"result": {"state": {"exit_code": 0}}}}
        self.session.request.side_effect = [
            resp(404, {"error": "Image not found"}), resp(200, {"images": images}),
            resp(201, {"uuid": op}), resp(200, status), resp(200, {"uuid": image}),
        ]
        sb.build(self.session, replace_missing=True)
        sb.build(self.session)
        self.assertEqual([call.args[0] for call in self.session.request.call_args_list],
                         ["GET", "GET", "POST", "GET", "GET"])
        self.assertEqual(json.loads(self.path.read_text())["image"], image)
        self.assertEqual(json.loads(next((self.path.parent / "runs").glob("*.json")).read_text()), self.old)

    def test_check_only_cannot_submit(self):
        self.session.request.return_value = resp(200, {"uuid": self.image})
        context = Mock()
        context.__enter__ = Mock(return_value=self.session)
        context.__exit__ = Mock(return_value=False)
        with patch("sys.argv", ["sandbox.py", "check"]), patch.object(sb, "connect", return_value=context):
            sb.main()
        self.assertEqual(self.session.request.call_count, 1)
        self.assertEqual(self.session.request.call_args.args[0], "GET")

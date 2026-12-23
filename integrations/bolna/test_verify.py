import unittest
from unittest.mock import patch

import verify


class ShopTests(unittest.TestCase):
    def test_settings(self):
        body = verify.request_body()
        self.assertTrue(body["stream"])
        self.assertEqual(body["model"], verify.MODEL)
        self.assertIn("Sunday is closed", body["messages"][0]["content"])
        self.assertEqual(body["messages"][1]["content"], verify.QUESTION)

    def test_stream(self):
        lines = [b': keepalive', b'data: {"choices":[{"delta":{"role":"assistant"}}]}',
                 b'data: {"choices":[{"delta":{"content":"We are "}}]}',
                 b'data: {"choices":[{"delta":{"content":"closed."}}]}',
                 b'data: [DONE]']
        self.assertEqual(verify.answer(lines), "We are closed.")

    def test_bad_streams(self):
        for lines in ([], [b'data: [DONE]'], [b'data: {"error":{}}'],
                      [b'data: {"choices":[{"finish_reason":"length"}]}']):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                verify.answer(lines)

    @patch("verify.urlopen")
    def test_missing_model_stops_before_chat(self, fetch):
        fetch.return_value.__enter__.return_value.read.return_value = b'{"data":[]}'
        with self.assertRaisesRegex(ValueError, "absent"):
            verify.verify("offline")
        fetch.assert_called_once()

"""Dataset checks with synthetic rows only. No credentials, downloads or ML libraries."""

import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import prepare


class TestPreparation(unittest.TestCase):
    def test_each_field_encodes_its_value_and_position(self):
        ids = prepare.encode(list(range(16)))
        self.assertEqual((len(ids), ids[-1]), (241, 25))
        for j in range(16):
            on, off = 3001 + 2 * j, 3000 + 2 * j
            self.assertEqual(ids[15 * j:15 * (j + 1)], [on] * j + [off] * (15 - j))

    def test_bad_measurements_are_rejected(self):
        for x in ([0] * 15, [1] * 17, *([v] + [0] * 15 for v in (-1, 16, 2.5, False))):
            with self.subTest(x=x), self.assertRaises(ValueError):
                prepare.encode(x)

    def test_only_the_answer_has_loss_and_never_enters_the_prefix(self):
        x = [3] * 16
        for letter, token in (("A", 32), ("Z", 57)):
            row = prepare.training_row(letter, x)
            self.assertEqual(row["input_ids"], prepare.encode(x) + [token])
            self.assertEqual(row["labels"], [-100] * 241 + [token])
            self.assertEqual(row["attention_mask"], [1] * 242)
        for bad in ("", "a", "BCN"):
            with self.assertRaises(ValueError):
                prepare.training_row(bad, x)

    def test_original_boundary_and_repeat_removal(self):
        # Each integer gives one unique vector of sixteen hexadecimal digits.
        rows = [("Q", tuple(int(c, 16) for c in f"{i:016x}")) for i in range(16_201)]
        rows[501] = rows[9]
        rows[16_008] = rows[8]
        train, valid, test = prepare.split(rows)
        self.assertEqual((len(train), len(valid), len(test)), (15_599, 400, 160))
        self.assertEqual(set(train + valid), set(range(16_000)) - {501})
        self.assertTrue(set(train).isdisjoint(valid))
        self.assertTrue(min(test) >= 16_000)
        self.assertNotIn(16_008, test)
        self.assertEqual((train, valid, test), prepare.split(rows))
        rows[501] = ("R", rows[9][1])
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            prepare.split(rows)

    def test_scan_numbering_and_reference_count(self):
        self.assertEqual(len(set(prepare.REFERENCES)), 78)
        rows = [("A", (i % 16,) * 16) for i in range(160)]
        scans = list(prepare.scan_rows(rows, range(160)))
        self.assertEqual([scans[i]["id"] for i in (0, 39, 40, 159)], ["A001", "A040", "B001", "D040"])
        self.assertEqual(len({sample["id"] for sample in scans}), 160)

    def test_zip_and_file_validate_the_same_uncompressed_bytes(self):
        raw = b"A," + b"0," * 15 + b"1\n"
        with tempfile.TemporaryDirectory() as tmp:
            source, archive = Path(tmp) / "test.data", Path(tmp) / "test.zip"
            source.write_bytes(raw)
            with zipfile.ZipFile(archive, "w") as out:
                out.writestr("letter-recognition.data", raw)
            for path in (source, archive):
                with self.assertRaisesRegex(ValueError, "checksum"):
                    prepare.read_rows(path)
                with patch.object(prepare, "SOURCE_DIGEST", hashlib.sha256(raw).hexdigest()):
                    self.assertEqual(prepare.read_rows(path), [("A", (0,) * 15 + (1,))])


if __name__ == "__main__":
    unittest.main()

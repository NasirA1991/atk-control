"""Synthetic Bitmouse feature reports. No HID access."""
import unittest

from scripts.decode_hub_features import decode_features


class FeatureTests(unittest.TestCase):
    def test_each_flag_is_independent(self):
        for bit, name in enumerate(("DPI toggle", "Reverse scrolling", "Sensor offset V2",
                                    "13K sensor mode", "Turn around", "Glass mode",
                                    "LOD 26", "Frame sync")):
            reply = bytes.fromhex("72 00 03 01 b1 01") + bytes([1 << bit])
            flags = decode_features(reply)
            self.assertEqual([key for key, value in flags.items() if value], [name])
            self.assertEqual(flags, decode_features(b"\x08" + reply + bytes(56)))

    def test_error_status_is_rejected(self):
        with self.assertRaises(ValueError):
            decode_features(bytes.fromhex("08 72 ff 03 01 b1 01 82"))

    def test_invalid_is_distinct_from_all_false(self):
        reply = bytes.fromhex("08 72 00 03 00 b1 01 00")
        self.assertFalse(any(decode_features(reply).values()))
        for size in range(len(reply)):
            with self.assertRaises(ValueError):
                decode_features(reply[:size])
        for idx, invalid in ((1, 0), (2, 0x73), (2, 255), (4, 3), (5, 0x27), (6, 2)):
            with self.assertRaises(ValueError):
                decode_features(reply[:idx] + bytes([invalid]) + reply[idx + 1:])

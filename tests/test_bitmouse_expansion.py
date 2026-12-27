"""Read-only Bitmouse identity coverage and safety gates.

These tests use the existing mock transports and synthetic register images.
They do not claim a physical verification of the added identities.
"""

from __future__ import annotations

import unittest
from unittest.mock import Mock

from test_capabilities import session

from atk_control import devices
from atk_control.protocol import ProtocolError

NEW_READ_ONLY = (
    (1, 1, 0x1154, "ATK ZERO", "PAW3950Ultra"),
    (1, 2, 0x1211, "ATK A9 Ultimate 3.0", "PAW3950Ultra"),
    (1, 3, 0x123A, "ATK Ghost Ultimate", "PAW3950Ultra"),
    (1, 4, 0x1251, "ATK A9 Mini +", "PAW3955MASTER"),
    (1, 8, 0x129E, "ATK ZERO +", "PAW3955MASTER"),
    (2, 4, 0x1224, "ATK A9 Plus NK", "PAW3395Ultra"),
    (2, 13, 0x1263, "ATK A9 Plus NK", "PAW3950Ultra"),
    (2, 26, 0x1300, "ATK A9 Plus NK", "PAW3950DM"),
    (2, 29, 0x1305, "ATK A9 3.0 NK", "CORE26K"),
)


def v2_fixture(identity, product_id, product_name="Synthetic Bitmouse"):
    ctl = session("v2", identity)
    ctl.info.product_id = product_id
    ctl.info.product_name = product_name
    return ctl


class ReadOnlyBitmouseTests(unittest.TestCase):
    def test_new_profiles_are_read_only_with_no_writable_feature(self):
        for cid, mid, product_id, name, sensor in NEW_READ_ONLY:
            with self.subTest(cid=cid, mid=mid):
                ctl = v2_fixture((cid, mid), product_id, name)
                state = ctl.read_full()
                self.assertIsNotNone(ctl.model)
                self.assertEqual(state.model_name, name)
                self.assertEqual(state.sensor, sensor)
                self.assertEqual(state.support, devices.SUPPORT_RECOGNISED)
                self.assertTrue(state.read_only)
                self.assertFalse(state.telemetry_only)
                self.assertFalse(any(
                    access == "writable"
                    for access in state.feature_access.values()
                ))
                if (cid, mid) != (1, 1):
                    self.assertIsNone(state.lod_mm)
                    self.assertFalse(ctl.caps.lift_off_choices)
                self.assertFalse(state.dpi_writable)
                self.assertFalse(state.supports_button_remap)

    def test_new_profiles_reject_writes_before_transport_access(self):
        for cid, mid, product_id, name, _sensor in NEW_READ_ONLY:
            with self.subTest(cid=cid, mid=mid):
                ctl = v2_fixture((cid, mid), product_id, name)
                state = ctl.read_full()
                ctl.transport.set_rate = Mock()
                ctl.transport.set_debounce = Mock()
                with self.assertRaises(ProtocolError):
                    ctl.set_polling(500)
                with self.assertRaises(ProtocolError):
                    ctl.set_debounce(8)
                ctl.transport.set_rate.assert_not_called()
                ctl.transport.set_debounce.assert_not_called()
                self.assertFalse(state.can_write("dpi"))

    def test_shared_receiver_cannot_select_a_different_bitmouse_model(self):
        # 1,1 is ATK ZERO; a 0x1216 receiver is reviewed only for other
        # paired mice and must not make this model writable or decoded.
        ctl = v2_fixture((1, 1), 0x1216, "ATK NK mouse NANO dongle")
        state = ctl.read_full()
        self.assertIsNone(ctl.model)
        self.assertTrue(state.telemetry_only)
        self.assertTrue(state.read_only)
        self.assertFalse(any(
            access == "writable" for access in state.feature_access.values()
        ))

    def test_zero_receiver_pid_selects_the_reviewed_zero_profile(self):
        ctl = v2_fixture((1, 1), 0x1155, "ATK ZERO")
        state = ctl.read_full()
        self.assertIsNotNone(ctl.model)
        self.assertEqual(ctl.model.cid, 1)
        self.assertEqual(ctl.model.mid, 1)
        self.assertEqual(state.model_name, "ATK ZERO")
        self.assertTrue(state.via_receiver)
        self.assertTrue(state.read_only)

    def test_conflicting_cid_mid_identities_stay_protocol_specific(self):
        self.assertEqual(devices.MODEL_BY_CIDMID[(1, 8)].name, "ATK F1 Ultimate 2.0")
        self.assertEqual(devices.V2_MODEL_BY_CIDMID[(1, 8)].name, "ATK ZERO +")
        self.assertEqual(devices.MODEL_BY_CIDMID[(2, 27)].name, "VXE R1 Pro Max")
        self.assertEqual(
            devices.V2_MODEL_BY_CIDMID[(2, 27)].name,
            "ATK Dragonfly A9 Pro Max 2.0",
        )
        self.assertEqual(devices.MODEL_BY_CIDMID[(2, 29)].name, "VXE R1 SE")
        self.assertEqual(devices.V2_MODEL_BY_CIDMID[(2, 29)].name, "ATK A9 3.0 NK")
        self.assertEqual(devices.MODEL_BY_CIDMID[(1, 3)].name, "ATK A9 Ultimate")
        self.assertEqual(devices.V2_MODEL_BY_CIDMID[(1, 3)].name, "ATK Ghost Ultimate")

        v1 = session("v1", (1, 8))
        v2 = v2_fixture((1, 8), 0x129E, "ATK ZERO +")
        self.assertEqual(v1.read_full().model_name, "ATK F1 Ultimate 2.0")
        self.assertEqual(v2.read_full().model_name, "ATK ZERO +")

    def test_new_models_have_reviewed_usb_ids_and_evidence(self):
        for cid, mid, product_id, name, sensor in NEW_READ_ONLY:
            model = devices.V2_MODEL_BY_CIDMID[(cid, mid)]
            self.assertIn((0x373B, product_id), model.usb_ids)
            self.assertTrue(model.require_usb_match)
            self.assertTrue(model.evidence)
            self.assertEqual(model.sensor, sensor)
            self.assertEqual(model.name, name)


if __name__ == "__main__":
    unittest.main()

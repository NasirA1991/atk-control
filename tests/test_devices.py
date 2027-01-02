"""Capability and model database tests."""

from __future__ import annotations

import unittest

from atk_control import devices, protocol


class ModelTests(unittest.TestCase):
    def test_receiver_classification_agrees_with_device_info(self):
        for pid, name, expected in (
            (0x11B6, "ATK A9 Ultimate 8K", False),
            (0x11D9, "ATK 8K", True),
            (0xFFFF, "4K Receiver", True),
            (0xFFFF, "8K Dongle", True),
        ):
            with self.subTest(pid=pid, name=name):
                info = protocol.DeviceInfo("/fake", 0x373B, pid, name)
                self.assertEqual(info.is_receiver, expected)
                self.assertEqual(devices.receiver_for(pid, name) is not None, expected)

    def test_mad_r_identity(self) -> None:
        model = devices.model_for(2, 49, 0x373B, 0x1040)
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "MAD R")
        self.assertEqual(model.sensor, "PAW3395")

    def test_r1_transport_resolution(self) -> None:
        model = devices.model_for(2, 12, 0x3554, 0xF58F, "VXE R1")
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.brand, "VXE")

    def test_r1_pro_identity_on_1k_receiver(self) -> None:
        model = devices.model_for(2, 8, 0x3554, 0xF58A, "Compx VXE NordicMouse 1K Dongle")
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "VXE R1 Pro")
        receiver = devices.receiver_for(0xF58A, "Compx VXE NordicMouse 1K Dongle")
        self.assertIsNotNone(receiver)
        assert receiver is not None
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.polling_rates, [125, 250, 500, 1000])
        self.assertEqual(caps.link_ceiling, 1000)

    def test_unknown_falls_back_to_usb(self) -> None:
        self.assertIsNone(devices.model_for(None, None, 0x373B, 0x9999))
        caps = devices.capabilities_for(model=None, receiver=None,
                                        sensor_name=None, usb_name="Compx Mystery Mouse")
        self.assertEqual(caps.name, "Mystery Mouse")

    def test_experimental_catalog_entry(self) -> None:
        model = devices.model_for(2, 36, 0x373B, 0x1014)
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "ATK F1 Pro")
        self.assertEqual(model.sensor, "PAW3950")
        self.assertTrue(model.experimental)

    def test_core26k_sensor(self) -> None:
        sensor = devices.SENSORS["CORE26K"]
        self.assertEqual(sensor.min_dpi, 50)
        self.assertEqual(sensor.max_dpi, 26000)
        self.assertIn(26000, sensor.options())

    def test_paw3955_sensor(self) -> None:
        sensor = devices.SENSORS["PAW3955"]
        self.assertEqual(sensor.family, "step50")
        self.assertEqual(sensor.min_dpi, 50)
        self.assertEqual(sensor.max_dpi, 50000)
        self.assertIn(50000, sensor.options())

    def test_a9_ultimate_identity(self) -> None:
        model = devices.model_for(1, 3, 0x373B, 0x11B6, "Compx ATK A9 Ultimate")
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "ATK A9 Ultimate")
        self.assertEqual(model.brand, "ATK")
        # ATK HUB's model table lists this identity with a PAW3950Ultra.
        self.assertEqual(model.sensor, "PAW3950Ultra")
        self.assertEqual(model.sensor_profile.max_dpi, 42000)
        self.assertEqual(model.sensor_profile.family, "ultra")
        self.assertTrue(model.button_remap)
        self.assertEqual(model.support, devices.SUPPORT_VERIFIED)
        self.assertIn("issue #11", model.evidence)
        self.assertFalse(model.experimental)
        self.assertIs(devices.MODEL_BY_USB[(0x373B, 0x11B6)], model)

    def test_a9_ultra_max_2_identity_and_capabilities(self) -> None:
        model = devices.model_for(
            1, 37, 0x373B, 0x11FE, "Compx Wireless mouse 8k NANO dongle-L"
        )
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "ATK A9 Ultra Max 2.0 Tri-Mode")
        self.assertEqual(model.sensor, "PAW3950Ultra")
        self.assertEqual(model.support, devices.SUPPORT_VERIFIED)
        self.assertIn("373b:11fe", model.evidence)
        self.assertTrue(model.button_remap)
        receiver = devices.receiver_for(0x11FE, "Compx Wireless mouse 8k NANO dongle-L")
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.link_ceiling, 8000)
        self.assertNotIn(0, caps.debounce_options)
        self.assertFalse(caps.dpi_lighting)
        self.assertFalse(caps.stage_colors)
        self.assertIsNone(devices.MODEL_BY_USB.get((0x373B, 0x11FE)))

    def test_atk_f1_v3_ultimate_identity(self) -> None:
        model = devices.model_for(
            1, 62, 0x373B, 0x1278, "Compx Wireless mouse 8k dongle-L"
        )
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "ATK F1 V3 Ultimate+")
        self.assertEqual(model.sensor, "PAW3955")
        self.assertTrue(model.dpi_writable)
        self.assertEqual(model.support, devices.SUPPORT_EXPERIMENTAL)
        self.assertTrue(model.button_remap)
        self.assertTrue(model.angle_supported)
        self.assertTrue(model.dpi_lighting)
        self.assertTrue(model.performance_mode)
        self.assertTrue(model.stage_colors)
        # The 8K dongle is shared, so the USB id must not identify the model.
        self.assertIsNone(devices.MODEL_BY_USB.get((0x373B, 0x1278)))

    def test_mad_r_plus_legacy_identity_matches_hub_name(self) -> None:
        model = devices.model_for(2, 133, 0x373B, 0x132B, "MAD R+")
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "MAD R+")
        self.assertEqual(model.sensor, "PAW3950Ultra")
        self.assertEqual(model.support, devices.SUPPORT_EXPERIMENTAL)
        self.assertFalse(model.bottom_button)

    def test_atk_a9_plus_3_identity(self) -> None:
        model = devices.v2_model_for(2, 34, 0x373B, 0x1216, "ATK NK mouse NANO dongle")
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "ATK A9 Plus 3.0")
        self.assertEqual(model.sensor, "PAW3950Ultra")
        self.assertTrue(model.dpi_writable)
        self.assertEqual(model.support, devices.SUPPORT_VERIFIED)
        self.assertIn("Issue #17", model.evidence)
        self.assertTrue(model.button_remap)
        self.assertTrue(model.normalizes_default_buttons)
        self.assertFalse(model.angle_supported)
        self.assertFalse(model.dpi_lighting)
        self.assertFalse(model.stage_colors)
        self.assertFalse(model.performance_mode)
        receiver = devices.receiver_for(0x1216, "ATK NK mouse NANO dongle")
        self.assertIsNotNone(receiver)
        assert receiver is not None
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.polling_rates, [125, 250, 500, 1000])
        self.assertEqual(caps.debounce_options, [1, 2, 4, 8, 15, 20])

    def test_atk_a9_nb_ultra_identity(self) -> None:
        model = devices.model_for(
            2, 115, 0x373B, 0x11F4, "Compx Wireless mouse-8K TOWER dongle"
        )
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "ATK A9 NB Ultra")
        self.assertEqual(model.sensor, "PAW3950Ultra")
        self.assertTrue(model.dpi_writable)
        self.assertEqual(model.support, devices.SUPPORT_EXPERIMENTAL)
        self.assertTrue(model.button_remap)
        self.assertTrue(model.angle_supported)
        self.assertTrue(model.dpi_lighting)
        self.assertTrue(model.stage_colors)
        self.assertFalse(model.performance_mode)
        receiver = devices.receiver_for(0x11F4, "Compx Wireless mouse-8K TOWER dongle")
        self.assertIsNotNone(receiver)
        assert receiver is not None
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.polling_rates[-1], 8000)

    def test_vxe_r1_se_plus_hypercore_identity(self) -> None:
        model = devices.v2_model_for(
            2, 22, 0x373B, 0x133F, "MADLIONS Wireless mouse -1k dongle"
        )
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "VXE R1 SE+ (HyperCore 26K)")
        self.assertEqual(model.brand, "VXE")
        self.assertEqual(model.sensor, "CORE26K")
        self.assertTrue(model.dpi_writable)
        self.assertEqual(model.support, devices.SUPPORT_VERIFIED)
        self.assertIn("issue #21", model.evidence)
        self.assertTrue(model.button_remap)
        self.assertTrue(model.normalizes_default_buttons)
        self.assertTrue(model.performance_mode)
        self.assertFalse(model.angle_supported)
        self.assertFalse(model.dpi_lighting)
        self.assertFalse(model.stage_colors)
        receiver = devices.receiver_for(0x133F, "MADLIONS Wireless mouse -1k dongle")
        self.assertIsNotNone(receiver)
        assert receiver is not None
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.polling_rates, [125, 250, 500, 1000])
        self.assertEqual(caps.debounce_options, [1, 2, 4, 8, 15, 20])

    def test_vxe_r2_se_nk_is_read_only_until_the_report_arrives(self) -> None:
        model = devices.v2_model_for(2, 19, 0x373B, 0x1216, "ATK NK mouse NANO dongle")
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "VXE R2 SE NK")
        self.assertEqual(model.brand, "VXE")
        self.assertEqual(model.sensor, "PAW3315")
        self.assertEqual(model.support, devices.SUPPORT_RECOGNISED)
        self.assertTrue(model.read_only)
        self.assertFalse(model.button_remap)

    def test_vxe_r1_nk_is_a_separate_v2_identity(self) -> None:
        model = devices.v2_model_for(2, 8, 0x373B, 0x1216, "ATK NK mouse NANO dongle")
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "VXE R1 NK")
        self.assertEqual(model.brand, "VXE")
        self.assertEqual(model.sensor, "PAW3395SE")
        self.assertEqual(model.max_polling, 1000)
        self.assertTrue(model.button_remap)
        self.assertTrue(model.normalizes_default_buttons)
        self.assertFalse(model.angle_supported)
        self.assertFalse(model.dpi_lighting)
        self.assertFalse(model.stage_colors)
        # CID/MID 2,8 is still the wired v1 R1 Pro in the older table.
        self.assertEqual(devices.MODEL_BY_CIDMID[(2, 8)].name, "VXE R1 Pro")

    def test_hub_no_zero_debounce_gate_is_applied_to_v2_identities(self) -> None:
        for cid, mid in ((2, 1), (2, 8), (2, 14), (2, 27)):
            with self.subTest(cid=cid, mid=mid):
                model = devices.V2_MODEL_BY_CIDMID[(cid, mid)]
                caps = devices.capabilities_for(model=model, receiver=None)
                self.assertEqual(caps.debounce_options, [1, 2, 4, 8, 15, 20])

    def test_vxe_r1_nk_v1_identity(self) -> None:
        model = devices.model_for(
            2, 67, 0x373B, 0x10C9, "ATK NearLink Dongle"
        )
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "VXE R1 NK")
        self.assertEqual(model.brand, "VXE")
        self.assertEqual(model.sensor, "PAW3395SE")
        self.assertEqual(model.max_polling, 1000)
        self.assertEqual(model.support, devices.SUPPORT_VERIFIED)
        self.assertFalse(model.read_only)
        self.assertIn("issue #26", model.evidence)
        self.assertTrue(model.dpi_writable)
        self.assertTrue(model.button_remap)
        self.assertTrue(model.performance_mode)
        self.assertEqual(model.angle_supported, False)
        self.assertTrue(model.dpi_lighting)
        self.assertTrue(model.stage_colors)
        receiver = devices.receiver_for(0x10C9, "ATK NearLink Dongle")
        self.assertIsNotNone(receiver)
        assert receiver is not None
        self.assertEqual(receiver.name, "ATK NearLink Dongle")
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.link_ceiling, 1000)
        self.assertEqual(caps.polling_rates, [125, 250, 500, 1000])
        # The NearLink dongle is shared.  Without identity, do not grant the
        # model from the USB ID alone.
        self.assertIsNone(devices.model_for(None, None, 0x373B, 0x10C9))

    def test_vxe_r1_s_nk_is_a_verified_v2_identity(self) -> None:
        for product_id, product_name in (
            (0x1216, "ATK NK mouse NANO dongle"),
            (0x124D, "ATK VXE R1 S NK"),
        ):
            with self.subTest(product_id=product_id):
                model = devices.v2_model_for(
                    2, 9, 0x373B, product_id, product_name
                )
                self.assertIsNotNone(model)
                assert model is not None
                self.assertEqual(model.name, "VXE R1 S NK")
                self.assertEqual(model.brand, "VXE")
                self.assertEqual(model.sensor, "PAW3311")
                self.assertEqual(model.support, devices.SUPPORT_VERIFIED)
                self.assertFalse(model.read_only)
                self.assertEqual(model.max_polling, 1000)
                self.assertTrue(model.button_remap)
                self.assertTrue(model.bottom_button)
                self.assertTrue(model.normalizes_default_buttons)
                self.assertFalse(model.angle_supported)
                self.assertFalse(model.dpi_lighting)
                self.assertFalse(model.stage_colors)
                self.assertFalse(model.performance_mode)
                self.assertFalse(model.sensor_max)
                self.assertEqual(
                    model.debounce_options, (1, 2, 4, 8, 15, 20)
                )
                self.assertIn("issue #36", model.evidence.lower())
        self.assertIsNone(
            devices.v2_model_for(None, None, 0x373B, 0x1216, "ATK NK mouse NANO dongle")
        )


    def test_vxe_r1_se_plus_second_identity(self) -> None:
        model = devices.model_for(2, 32, 0x373B, 0x1085, "CX Wireless mouse -1k dongle")
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "VXE R1 SE+")
        self.assertEqual(model.sensor, "PAW3395SE")
        self.assertEqual(model.support, devices.SUPPORT_EXPERIMENTAL)
        self.assertTrue(model.button_remap)
        self.assertFalse(model.read_only)

    def test_vxe_r1_se_plus_leaves_the_read_only_catalog(self) -> None:
        model = devices.model_for(2, 31, 0x373B, 0x1085, "CX Wireless mouse -1k dongle")
        self.assertIsNotNone(model)
        assert model is not None
        self.assertEqual(model.name, "VXE R1 SE+")
        self.assertEqual(model.sensor, "PAW3395SE")
        self.assertFalse(model.experimental)
        self.assertTrue(model.button_remap)
        self.assertNotIn(
            (2, 31), {(entry.cid, entry.mid) for entry in devices.EXPERIMENTAL_MODELS}
        )
        receiver = devices.receiver_for(0x1085, "CX Wireless mouse -1k dongle")
        self.assertIsNotNone(receiver)
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.link_ceiling, 1000)
        self.assertEqual(caps.polling_rates, [125, 250, 500, 1000])
        self.assertEqual(caps.sensor.max_dpi, 18000)


class SupportLevelTests(unittest.TestCase):
    """The level in the table is the only source of truth for write access."""

    def _all_models(self):
        return devices.MODELS + devices.EXPERIMENTAL_MODELS + devices.V2_MODELS

    def test_every_entry_declares_a_known_level(self) -> None:
        allowed = {
            devices.SUPPORT_RECOGNISED,
            devices.SUPPORT_EXPERIMENTAL,
            devices.SUPPORT_VERIFIED,
        }
        for model in self._all_models():
            self.assertIn(model.support, allowed, model.name)

    def test_verified_entries_carry_evidence(self) -> None:
        verified = [m for m in self._all_models() if m.support == devices.SUPPORT_VERIFIED]
        self.assertTrue(verified, "no verified model in the table")
        for model in verified:
            self.assertTrue(model.evidence.strip(), f"{model.name} has no evidence")

    def test_read_only_follows_the_level(self) -> None:
        for model in self._all_models():
            self.assertEqual(
                model.read_only, model.support == devices.SUPPORT_RECOGNISED, model.name
            )

    def test_catalog_entries_are_read_only(self) -> None:
        for model in devices.EXPERIMENTAL_MODELS:
            self.assertTrue(model.read_only, model.name)

    def test_every_sensor_exists(self) -> None:
        names = set(devices.SENSORS) | {"Unknown sensor"}
        for model in self._all_models():
            self.assertIn(model.sensor, names, f"{model.name} names an unknown sensor")

    def test_identities_are_unique_per_table(self) -> None:
        for table in (devices.MODELS, devices.EXPERIMENTAL_MODELS, devices.V2_MODELS):
            keys = [(m.cid, m.mid) for m in table]
            self.assertEqual(len(keys), len(set(keys)))

    def test_an_unknown_sensor_blocks_dpi_writes_only(self) -> None:
        model = devices.Model(9, 9, "Test Mouse", "ATK", "Unknown sensor", 1000)
        self.assertFalse(model.dpi_writable)
        self.assertTrue(devices.MODEL_BY_CIDMID[(2, 31)].dpi_writable)


class CapabilityTests(unittest.TestCase):
    def test_8k_receiver(self) -> None:
        model = devices.MODEL_BY_CIDMID[(2, 49)]
        receiver = devices.receiver_for(0x1040, "Compx MAD 8K DONGLE")
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.link_ceiling, 8000)
        self.assertEqual(caps.polling_rates[-1], 8000)
        self.assertIn(4000, caps.polling_rates)

    def test_4k_receiver(self) -> None:
        receiver = devices.receiver_for(0x11A9, "Wireless mouse 4k dongle")
        self.assertIsNotNone(receiver)
        assert receiver is not None
        self.assertEqual(receiver.max_polling, 4000)

    def test_cable_is_one_kilohertz(self) -> None:
        model = devices.MODEL_BY_CIDMID[(2, 49)]
        caps = devices.capabilities_for(model=model, receiver=None)
        self.assertEqual(caps.link_ceiling, 1000)
        self.assertEqual(caps.polling_rates, [125, 250, 500, 1000])

    def test_a9_ultimate_cable_uses_its_reported_rate(self) -> None:
        model = devices.MODEL_BY_CIDMID[(1, 3)]
        caps = devices.capabilities_for(model=model, receiver=None, active_polling=4000)
        self.assertEqual(caps.link_ceiling, 4000)
        self.assertEqual(caps.polling_rates, [125, 250, 500, 1000, 2000, 4000])
        # The 8 kHz dongle is the only link that advertises 8000 Hz.
        dongle = devices.receiver_for(0x11D9, "Compx Wireless mouse 8k dongle-L")
        self.assertIsNotNone(dongle)
        assert dongle is not None
        caps = devices.capabilities_for(model=model, receiver=dongle, active_polling=4000)
        self.assertEqual(caps.link_ceiling, 8000)
        self.assertEqual(caps.polling_rates[-1], 8000)

    def test_vxe_r1_nk_receiver_ceiling(self) -> None:
        model = devices.V2_MODEL_BY_CIDMID[(2, 8)]
        receiver = devices.receiver_for(0x1216, "ATK NK mouse NANO dongle")
        self.assertIsNotNone(receiver)
        assert receiver is not None
        self.assertEqual(receiver.max_polling, 1000)
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.link_ceiling, 1000)
        self.assertEqual(caps.polling_rates, [125, 250, 500, 1000])

    def test_vxe_4k_receiver(self) -> None:
        receiver = devices.receiver_for(0xF505, "Compx VGN Dragonfly 4K Receiver")
        self.assertIsNotNone(receiver)
        assert receiver is not None
        self.assertEqual(receiver.max_polling, 4000)
        self.assertIn("4K", receiver.name)
        model = devices.model_for(2, 8, 0x3554, 0xF505, "Compx VGN Dragonfly 4K Receiver")
        assert model is not None
        caps = devices.capabilities_for(model=model, receiver=receiver)
        self.assertEqual(caps.polling_rates, [125, 250, 500, 1000, 2000, 4000])

    def test_new_write_capabilities_are_gated_per_model(self) -> None:
        mad = devices.MODEL_BY_CIDMID[(2, 54)]
        r1 = devices.MODEL_BY_CIDMID[(2, 8)]
        plain_r1 = devices.MODEL_BY_CIDMID[(2, 11)]
        for model in (mad, r1):
            self.assertTrue(model.button_remap)
            self.assertTrue(model.sensor_max)
        self.assertFalse(plain_r1.button_remap)
        self.assertFalse(plain_r1.sensor_max)

    def test_lift_off_choices(self) -> None:
        mad_r = devices.capabilities_for(model=devices.MODEL_BY_CIDMID[(2, 49)], receiver=None)
        self.assertEqual(mad_r.lift_off_choices, [(1, 1.0), (2, 2.0)])
        paw3950 = devices.capabilities_for(model=devices.MODEL_BY_CIDMID[(2, 47)], receiver=None)
        self.assertEqual(paw3950.lift_off_choices, [(3, 0.7), (1, 1.0), (2, 2.0)])

    def test_receiver_ceiling_known(self) -> None:
        for pid, ceiling in ((0x1040, 8000), (0x11A9, 4000), (0xF58E, 1000)):
            self.assertEqual(protocol.RECEIVER_CEILINGS[pid], ceiling)

    def test_atk_f1_ultimate_profile(self) -> None:
        model = devices.MODEL_BY_CIDMID[(2, 42)]
        self.assertEqual(model.name, "ATK F1 Ultimate")
        self.assertEqual(model.sensor, "PAW3950Ultra")
        self.assertEqual(model.max_polling, 8000)
        self.assertEqual(model.support, devices.SUPPORT_VERIFIED)
        self.assertTrue(model.evidence)
        self.assertFalse(model.dpi_lighting)
        self.assertFalse(model.stage_colors)
        self.assertFalse(model.bottom_button)
        self.assertTrue(model.performance_mode)
        self.assertTrue(model.sensor_max)
        self.assertTrue(model.button_remap)
        caps = devices.capabilities_for(model=model, receiver=None)
        self.assertEqual(
            caps.lift_off_choices,
            [(code, round(0.6 + code * 0.1, 1)) for code in range(1, 12)],
        )


if __name__ == "__main__":
    unittest.main()

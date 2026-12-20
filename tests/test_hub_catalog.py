"""Offline parsing of the pinned ATK HUB filter declarations."""

from __future__ import annotations

import unittest

from docs.audit import hub_catalog


class HubCatalogTests(unittest.TestCase):
    def test_entries_requires_identity_and_decodes_device_features(self) -> None:
        text = (
            '{vendorId:14139,productId:1,usagePage:65284,usage:2,'
            'custom:{name:"ATK Test",sensor:n.PAW3395,mouseCidMid:"2,42",'
            'deviceFeatures:{[u.DpiRgb]:!1,[u.BottomButton]:!0}}}'
            '{vendorId:14139,productId:2,usagePage:65284,usage:2,'
            'receiver:!0,custom:{name:"Receiver only"}}'
        )
        rows = list(hub_catalog.entries(text))
        self.assertEqual(len(rows), 1)
        identity, usb, name, sensor, flags = rows[0]
        self.assertEqual(identity, (2, 42))
        self.assertEqual(usb, "373b:0001")
        self.assertEqual(name, "ATK Test")
        self.assertEqual(sensor, "PAW3395")
        self.assertIs(flags["DpiRgb"], False)
        self.assertIs(flags["BottomButton"], True)


if __name__ == "__main__":
    unittest.main()

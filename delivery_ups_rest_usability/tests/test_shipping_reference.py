from odoo.tests import tagged

from odoo.addons.stock.models.stock_picking import StockPicking

from .common import UPSUsabilityCommon


@tagged("post_install", "-at_install")
class TestShippingReference(UPSUsabilityCommon):
    def _shipment_references(self, picking: StockPicking) -> list | None:
        _packages, shipment_info, *_rest = self.ups_delivery._prepare_shipping_data(
            picking
        )
        return shipment_info.get("reference_number")

    def test_reference_replaces_picking_name(self):
        picking = self._make_picking(self.canadian_partner, "PO-123")
        self.assertEqual(
            self._shipment_references(picking), [{"Code": "PO", "Value": "PO-123"}]
        )

    def test_without_reference_picking_name_kept(self):
        picking = self._make_picking(self.canadian_partner)
        self.assertEqual(
            self._shipment_references(picking),
            [{"Code": "BM", "Value": picking.name}],
        )

    def test_long_reference_cut(self):
        picking = self._make_picking(self.canadian_partner, "X" * 40)
        self.assertEqual(self._shipment_references(picking)[0]["Value"], "X" * 35)

    def test_canadian_shipment_sends_reference(self):
        picking = self._make_picking(self.canadian_partner, "12345678901234")
        shipment = self._sent_shipment(picking)
        self.assertEqual(
            shipment["ReferenceNumber"], [{"Code": "PO", "Value": "12345678901234"}]
        )

    def test_us_domestic_shipment_sends_no_reference(self):
        """UPS refuses shipment references within the US: none is sent."""
        self.env.company.partner_id.write(
            {
                "country_id": self.env.ref("base.us").id,
                "state_id": self.env.ref("base.state_us_5").id,
                "zip": "90001",
            }
        )
        picking = self._make_picking(self.us_partner, "PO-123")
        self.assertNotIn("ReferenceNumber", self._sent_shipment(picking))

from odoo import Command
from odoo.tests import tagged

from odoo.addons.delivery_ups_rest.tests.common import DeliveryUPSCommon
from odoo.addons.delivery_ups_rest.tests.test_delivery_ups import _mock_request_call
from odoo.addons.stock.models.stock_picking import StockPicking


@tagged("post_install", "-at_install")
class TestShippingReference(DeliveryUPSCommon):
    """The UPS API, an external service, is replaced by delivery_ups_rest's mock."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        address = {
            "street": "1 rue Principale",
            "city": "Montréal",
            "zip": "H2X 1Y4",
            "phone": "5145550000",
        }
        canada, quebec = cls.env.ref("base.ca"), cls.env.ref("base.state_ca_qc")
        cls.env.company.partner_id.write(
            dict(address, country_id=canada.id, state_id=quebec.id)
        )
        cls.canadian_partner = cls.env["res.partner"].create(
            dict(
                address,
                name="Canadian Customer",
                country_id=canada.id,
                state_id=quebec.id,
            )
        )
        cls.us_partner = cls.env["res.partner"].create(
            dict(
                address,
                name="US Customer",
                zip="90001",
                city="Los Angeles",
                country_id=cls.env.ref("base.us").id,
                state_id=cls.env.ref("base.state_us_5").id,
            )
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Fancy box", "type": "consu", "weight": 10.0}
        )

    def _make_picking(self, partner, reference=False) -> StockPicking:
        picking_type = self.env.ref("stock.picking_type_out")
        picking = self.env["stock.picking"].create(
            {
                "partner_id": partner.id,
                "picking_type_id": picking_type.id,
                "carrier_id": self.ups_delivery.id,
                "shipping_reference": reference,
                "move_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "product_uom_qty": 1,
                            "location_id": picking_type.default_location_src_id.id,
                            "location_dest_id": partner.property_stock_customer.id,
                        }
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.move_ids.quantity = 1
        return picking

    def _shipment_references(self, picking: StockPicking) -> list | None:
        _packages, shipment_info, *_rest = self.ups_delivery._prepare_shipping_data(
            picking
        )
        return shipment_info.get("reference_number")

    def _sent_shipment(self, picking: StockPicking) -> dict:
        """The Shipment part of the request UPS gets when the delivery is shipped."""
        sent = {}

        def capture_shipment(endpoint, payload):
            if endpoint == "ship":
                sent.update(payload["ShipmentRequest"]["Shipment"])

        with _mock_request_call(capture_shipment):
            self.ups_delivery.send_shipping(picking)
        return sent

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

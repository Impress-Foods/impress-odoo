from odoo import Command

from odoo.addons.delivery_ups_rest.tests.common import DeliveryUPSCommon
from odoo.addons.delivery_ups_rest.tests.test_delivery_ups import _mock_request_call
from odoo.addons.sale.models.sale_order import SaleOrder
from odoo.addons.stock.models.stock_picking import StockPicking


class UPSUsabilityCommon(DeliveryUPSCommon):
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

    def _sent_shipment(self, picking: StockPicking) -> dict:
        """The Shipment part of the request UPS gets when the delivery is shipped."""
        sent = {}

        def capture_shipment(endpoint, payload):
            if endpoint == "ship":
                sent.update(payload["ShipmentRequest"]["Shipment"])

        with _mock_request_call(capture_shipment):
            self.ups_delivery.send_shipping(picking)
        return sent

    def _make_order(self, partner) -> SaleOrder:
        return self.env["sale.order"].create(
            {
                "partner_id": partner.id,
                "order_line": [
                    Command.create({"product_id": self.product.id, "price_unit": 20})
                ],
            }
        )

    def _sent_rate_shipment(self, order: SaleOrder) -> dict:
        """The Shipment part of the request UPS gets for the rate of an order."""
        sent = {}

        def capture_shipment(endpoint, payload):
            if endpoint == "rating":
                sent.update(payload["RateRequest"]["Shipment"])

        with _mock_request_call(capture_shipment):
            result = self.ups_delivery.rate_shipment(order)
        self.assertTrue(result["success"], result.get("error_message"))
        return sent

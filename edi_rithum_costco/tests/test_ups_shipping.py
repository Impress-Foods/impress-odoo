"""Costco deliveries with UPS: the delivery method, the PO on the label, booking."""

import base64
import re
from unittest import mock

from psycopg2 import IntegrityError

from odoo.exceptions import UserError
from odoo.tools import mute_logger

from .common import TRACKING, CostcoShipmentCase


class TestCostcoUps(CostcoShipmentCase):
    """UPS is an external service: its API call is replaced by ``_send_shipping``."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ups = cls.env["delivery.carrier"].create(
            {
                "name": "UPS Ground for Costco",
                "delivery_type": "fixed",
                "integration_level": "rate_and_ship",
                "book_before_validation": True,
                "product_id": cls.service.id,
                "costco_shipping_method": "Ground",
            }
        )

    def setUp(self):
        super().setUp()
        self.references = []  # the shipping reference of each delivery sent to UPS
        patcher = mock.patch.object(
            type(self.env["delivery.carrier"]),
            "send_shipping",
            autospec=True,
            side_effect=self._send_shipping,
        )
        self.send_shipping = patcher.start()
        self.addCleanup(patcher.stop)

    def _send_shipping(self, carrier, pickings):
        self.references.extend(pickings.mapped("shipping_reference"))
        # UPS returns one number per box, in the order of the boxes, joined by +.
        return [{"exact_price": 0.0, "tracking_number": "+".join(TRACKING)}]

    def _confirmations(self, picking):
        return self.env["edi.exchange.record"].search(
            [
                ("model", "=", "stock.picking"),
                ("res_id", "=", picking.id),
                ("type_id", "=", self.env.ref("edi_rithum_costco.costco_856_out").id),
            ]
        )

    def _book(self, picking):
        with mock.patch.object(self.env.registry["edi.backend"], "exchange_send"):
            picking.action_book_shipment()

    def _validate_booked(self, picking):
        with mock.patch.object(self.env.registry["edi.backend"], "exchange_send"):
            picking.with_context(skip_immediate=True).button_validate()

    # The delivery method

    def test_the_order_takes_the_delivery_method_costco_asks_for(self):
        order, picking = self._order()
        self.assertEqual(order.carrier_id, self.ups)
        self.assertEqual(picking.carrier_id, self.ups)
        self.assertFalse(order.activity_ids)

    def test_an_unknown_shipping_method_leaves_an_activity_on_the_order(self):
        order, picking = self._order(shipping_method="FEDX_SP")
        self.assertFalse(order.carrier_id)
        self.assertFalse(picking.carrier_id)
        self.assertEqual(
            order.activity_ids.activity_type_id,
            self.env.ref("mail.mail_activity_data_warning"),
        )
        self.assertIn("FEDX_SP", str(order.activity_ids.note))

    def test_an_order_without_a_shipping_method_takes_no_carrier(self):
        """A carrier with no Costco code must not match an empty TD505."""
        order, __ = self._order(shipping_method="")
        self.assertFalse(order.carrier_id)
        self.assertTrue(order.activity_ids)

    @mute_logger("odoo.sql_db")
    def test_two_delivery_methods_cannot_share_a_costco_code(self):
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.ups.copy({"name": "Duplicate", "costco_shipping_method": "Ground"})

    # The PO on the label

    def test_the_delivery_carries_the_po_number(self):
        order, picking = self._order()
        self.assertEqual(picking.shipping_reference, order.client_order_ref)

    def test_a_backorder_carries_the_po_number(self):
        order, picking = self._order(kits=3)
        picking.carrier_id = self.carrier  # validated without booking
        self._pack(picking, [2])
        self._validate(picking, tracking=TRACKING[:1])
        backorder = order.picking_ids - picking
        self.assertTrue(backorder)
        self.assertEqual(backorder.shipping_reference, order.client_order_ref)

    def test_a_delivery_without_a_reference_is_sent_with_the_po(self):
        order, picking = self._order()
        picking.shipping_reference = False
        self._pack(picking, [2, 1])
        self._book(picking)
        self.assertEqual(self.references, [order.client_order_ref])
        self.assertEqual(picking.shipping_reference, order.client_order_ref)

    def test_a_delivery_with_another_reference_is_not_sent(self):
        __, picking = self._order()
        picking.shipping_reference = "SOMETHING ELSE"
        self._pack(picking, [2, 1])
        with self.assertRaisesRegex(UserError, "Costco PO"):
            self._book(picking)
        self.assertFalse(self.references)
        self.assertFalse(picking.shipment_booked_date)

    def test_a_delivery_of_another_customer_keeps_its_reference(self):
        __, picking = self._order(from_edi=False)
        picking.sale_id.rithum_partner_id = False
        picking.shipping_reference = "THEIR REF"
        picking._costco_check_shipping_reference()
        self.assertEqual(picking.shipping_reference, "THEIR REF")

    # Booking, then validation at pickup

    def test_booking_sends_no_shipment_confirmation(self):
        __, picking = self._order()
        self._pack(picking, [2, 1])
        self._book(picking)
        self.assertTrue(picking.shipment_booked_date)
        self.assertEqual(picking.state, "assigned")
        self.assertFalse(self._confirmations(picking))

    def test_validating_a_booked_delivery_confirms_its_boxes_in_order(self):
        __, picking = self._order()
        self._pack(picking, [2, 1])
        self._book(picking)
        self._validate_booked(picking)
        self.assertEqual(picking.state, "done")
        self.assertEqual(len(self.send_shipping.call_args_list), 1)
        record = self._confirmations(picking)
        self.assertEqual(len(record), 1)
        text = base64.b64decode(record.exchange_file).decode("cp1252")
        self.assertRegex(text, r"(?m)^TD5\*B\*+Ground~$")
        self.assertEqual(re.findall(r"MAN\*CP\*(\w+)~", text), list(TRACKING))

    def test_a_delivery_cannot_be_validated_before_it_is_booked(self):
        __, picking = self._order()
        self._pack(picking, [2, 1])
        with self.assertRaisesRegex(UserError, "Book the shipment"):
            self._validate_booked(picking)

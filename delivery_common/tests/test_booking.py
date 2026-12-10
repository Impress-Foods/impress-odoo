import base64
from datetime import datetime
from unittest.mock import patch

from odoo import tools
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user

from .test_delivery_common import TestDeliveryCommon


class TestBookingCommon(TestDeliveryCommon):
    """A carrier whose API calls are replaced: the carrier is an external service."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.out.write({"print_label": True, "auto_print_delivery_label": True})
        cls.carrier = cls.env["delivery.carrier"].create(
            {
                "name": "Booking Carrier",
                "delivery_type": "fixed",
                "integration_level": "rate_and_ship",
                "book_before_validation": True,
                "product_id": cls.env["product.product"]
                .create({"name": "Booking Shipping", "type": "service"})
                .id,
            }
        )
        cls.pdf = tools.file_open("base/tests/minimal.pdf", "rb").read()

    def setUp(self):
        super().setUp()
        self.shipped = []  # (picking, picking_id in context) of each call
        self.failing = self.env["stock.picking"]
        patcher = patch.object(
            type(self.env["delivery.carrier"]),
            "send_shipping",
            autospec=True,
            side_effect=self._send_shipping,
        )
        self.send_shipping = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(
            type(self.env["delivery.carrier"]), "cancel_shipment", autospec=True
        )
        self.carrier_cancel = patcher.start()
        self.addCleanup(patcher.stop)

    def _send_shipping(self, carrier, pickings):
        results = []
        for picking in pickings:
            if picking in self.failing:
                raise UserError(self.env._("Carrier refused %s", picking.name))
            self.shipped.append((picking, picking.env.context.get("picking_id")))
            label = self.env["ir.attachment"].create(
                {
                    "name": f"LabelTEST-{picking.name}.pdf",
                    "datas": base64.b64encode(self.pdf),
                    "res_model": "stock.picking",
                    "res_id": picking.id,
                    "mimetype": "application/pdf",
                }
            )
            picking.shipping_label_attachment_id = label
            results.append({"exact_price": 0.0, "tracking_number": f"TRK-{picking.id}"})
        return results

    def make_booked_picking(self, **kwargs):
        picking = self.make_picking(**kwargs)
        picking.carrier_id = self.carrier
        return picking


class TestCarrierSetting(TestBookingCommon):
    def test_requires_rate_and_ship(self):
        """Only a carrier that creates shipments can book before validation."""
        with self.assertRaises(ValidationError):
            self.carrier.integration_level = "rate"

    def test_native_flow_books_at_validation(self):
        """Without the setting, the shipment is booked at validation, as before."""
        self.carrier.book_before_validation = False
        picking = self.make_booked_picking()
        self.assertFalse(picking.can_book_shipment)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(self.send_shipping.call_count, 1)
        self.assertFalse(picking.shipment_booked_date)

    def test_validation_refused_until_booked(self):
        picking = self.make_booked_picking()
        with self.assertRaisesRegex(UserError, "Book the shipment"):
            picking.button_validate()
        self.assertEqual(picking.state, "assigned")
        self.send_shipping.assert_not_called()


class TestBooking(TestBookingCommon):
    def test_book_then_validate(self):
        """Booking calls the carrier and moves nothing; validation books nothing."""
        picking = self.make_booked_picking()
        self.assertTrue(picking.can_book_shipment)

        result = picking.action_book_shipment()

        self.assertEqual(result["tag"], "do_multi_print")
        self.assertEqual(picking.state, "assigned")
        self.assertFalse(picking.date_done)
        self.assertTrue(picking.shipment_booked_date)
        self.assertEqual(picking.carrier_tracking_ref, f"TRK-{picking.id}")
        self.assertEqual(self.shipped, [(picking, picking.id)])
        self.assertFalse(picking.can_book_shipment)

        self.assertIs(picking.button_validate(), True)  # printed at booking

        self.assertEqual(picking.state, "done")
        self.assertEqual(self.send_shipping.call_count, 1)

    def test_book_several(self):
        pickings = self.make_booked_picking() | self.make_booked_picking()
        pickings.action_book_shipment()
        self.assertTrue(all(pickings.mapped("shipment_booked_date")))
        self.assertEqual(self.send_shipping.call_count, 2)

    def test_book_without_picked_flag(self):
        """As in a validation, quantities that are not marked picked are picked."""
        picking = self.make_booked_picking()
        picking.move_ids.picked = False
        picking.action_book_shipment()
        self.assertTrue(picking.shipment_booked_date)
        self.assertTrue(all(picking.move_ids.mapped("picked")))

    def test_refuses_partial_delivery(self):
        """A booked delivery cannot leave a backorder."""
        picking = self.make_booked_picking()
        picking.move_line_ids.quantity = 5
        with self.assertRaisesRegex(UserError, "does not send everything"):
            picking.action_book_shipment()
        self.send_shipping.assert_not_called()
        self.assertFalse(picking.backorder_ids)

    def test_runs_validation_checks(self):
        """A lot missing on a move line stops booking, as it stops validation."""
        product = self.env["product.product"].create(
            {"name": "Lot Product", "is_storable": True, "tracking": "lot"}
        )
        lot = self.env["stock.lot"].create({"name": "LOT1", "product_id": product.id})
        self.env["stock.quant"].create(
            {
                "product_id": product.id,
                "lot_id": lot.id,
                "quantity": 5,
                "location_id": self.location.id,
                "in_date": datetime.now(),
            }
        )
        picking = self.env["stock.picking"].create(
            {
                "location_id": self.location.id,
                "location_dest_id": self.partner_location.id,
                "picking_type_id": self.out.id,
                "partner_id": self.partner.id,
                "carrier_id": self.carrier.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": product.id,
                            "product_uom_qty": 5,
                            "location_id": self.location.id,
                            "location_dest_id": self.partner_location.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()
        picking.move_line_ids.write({"lot_id": False, "picked": True})

        with self.assertRaisesRegex(UserError, "Lot/Serial"):
            picking.action_book_shipment()
        self.send_shipping.assert_not_called()

    def test_refuses_what_cannot_be_booked(self):
        booked = self.make_booked_picking()
        booked.action_book_shipment()
        native = self.make_picking()
        native.carrier_id = self.carrier.copy({"book_before_validation": False})
        for picking in (booked, native):
            with self.assertRaisesRegex(UserError, "cannot be booked"):
                picking.action_book_shipment()
        with self.assertRaisesRegex(UserError, "Select the deliveries"):
            self.env["stock.picking"].action_book_shipment()

    def test_first_failure_raises(self):
        """Nothing was booked yet: the error stops everything."""
        first, second = self.make_booked_picking(), self.make_booked_picking()
        self.failing = first
        with self.assertRaisesRegex(UserError, "Carrier refused"):
            (first | second).action_book_shipment()
        self.assertFalse(second.shipment_booked_date)

    def test_later_failure_keeps_earlier_bookings(self):
        """A booking done at the carrier is kept; the failure goes on its delivery."""
        first, second = self.make_booked_picking(), self.make_booked_picking()
        self.failing = second

        result = (first | second).action_book_shipment()

        self.assertEqual(result["tag"], "do_multi_print")
        self.assertTrue(first.shipment_booked_date)
        self.assertFalse(second.shipment_booked_date)
        self.assertFalse(second.carrier_tracking_ref)
        self.assertEqual(second.state, "assigned")
        self.assertTrue(second.activity_ids)
        self.assertIn("Carrier refused", second.message_ids[0].body)
        # Only the booked delivery printed: the other prints when booked.
        self.assertFalse(second.autoprint_done)

    def test_cancel_shipment_unbooks(self):
        picking = self.make_booked_picking()
        picking.action_book_shipment()
        picking.cancel_shipment()
        self.assertFalse(picking.shipment_booked_date)
        self.assertFalse(picking.carrier_tracking_ref)
        self.assertFalse(picking.autoprint_done)
        self.assertTrue(picking.can_book_shipment)
        result = picking.action_book_shipment()
        self.assertEqual(result["tag"], "do_multi_print")  # prints again

    def test_requires_stock_rights(self):
        picking = self.make_booked_picking()
        user = new_test_user(self.env, login="no_stock", groups="base.group_user")
        with self.assertRaises(AccessError):
            picking.with_user(user).action_book_shipment()
        self.send_shipping.assert_not_called()


class TestBookingOverrideOrder(TestBookingCommon):
    """Booking returns from _action_done without calling super(): the overrides
    above this module's still run around it. Their code after super() must not
    run on a delivery that is only booked."""

    def _action_done_modules(self) -> list[str]:
        return [
            klass.__module__.split(".")[2]
            for klass in type(self.env["stock.picking"]).__mro__
            if "_action_done" in vars(klass)
        ]

    def test_booking_skips_connector_invoicing(self):
        """common_connector_library invoices the order after _action_done, for any
        delivery state: it must stay below this module, where booking never
        reaches it. Both have the same depth, and Odoo then loads by name."""
        modules = self._action_done_modules()
        if "common_connector_library" not in modules:
            self.skipTest("common_connector_library is not installed")
        self.assertLess(
            modules.index("delivery_common"),
            modules.index("common_connector_library"),
        )

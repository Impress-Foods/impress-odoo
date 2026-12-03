from odoo.exceptions import UserError

from .test_booking import TestBookingCommon

LOCKED = "the shipment is booked"


class TestBookingLock(TestBookingCommon):
    def setUp(self):
        super().setUp()
        self.picking = self.make_booked_picking()
        self.picking.action_book_shipment()
        self.line = self.picking.move_line_ids
        self.move = self.picking.move_ids

    def test_move_lines_locked(self):
        other_package = self.env["stock.package"].create({"name": "OTHER"})
        for vals in (
            {"quantity": 4},
            {"picked": False},
            {"result_package_id": other_package.id},
            {"result_package_id": False},
        ):
            with self.subTest(vals=vals), self.assertRaisesRegex(UserError, LOCKED):
                self.line.write(vals)
        with self.assertRaisesRegex(UserError, LOCKED):
            self.line.unlink()

    def test_moves_locked(self):
        with self.assertRaisesRegex(UserError, LOCKED):
            self.move.product_uom_qty = 12
        with self.assertRaisesRegex(UserError, LOCKED):
            self.env["stock.move"].create(
                {
                    "product_id": self.productB.id,
                    "product_uom_qty": 1,
                    "location_id": self.location.id,
                    "location_dest_id": self.partner_location.id,
                    "picking_id": self.picking.id,
                }
            )

    def test_package_locked(self):
        package = self.line.result_package_id
        with self.assertRaisesRegex(UserError, LOCKED):
            package.shipping_weight = 42
        with self.assertRaisesRegex(UserError, LOCKED):
            package.package_type_id = self.package_type.copy()
        package.name = "RENAMED"  # not sent to the carrier

    def test_picking_locked(self):
        other_partner = self.partner.copy({"name": "Someone Else"})
        with self.assertRaisesRegex(UserError, LOCKED):
            self.picking.partner_id = other_partner
        with self.assertRaisesRegex(UserError, LOCKED):
            self.picking.carrier_id = self.carrier.copy()
        with self.assertRaisesRegex(UserError, LOCKED):
            self.picking.shipping_reference = "PO-123"
        for action in (
            "action_cancel",
            "do_unreserve",
            "action_put_in_pack",
            "action_split_transfer",
        ):
            with self.subTest(action=action), self.assertRaisesRegex(UserError, LOCKED):
                getattr(self.picking, action)()
        self.assertEqual(self.picking.state, "assigned")

    def test_unchanged_values_and_other_fields_allowed(self):
        """Writing what is already there, or what the carrier did not get, is fine."""
        self.line.write({"quantity": self.line.quantity, "picked": True})
        self.move.product_uom_qty = self.move.product_uom_qty
        self.picking.partner_id = self.picking.partner_id
        self.picking.write({"note": "Fragile", "scheduled_date": "2030-01-01"})

    def test_cancel_shipment_unlocks(self):
        self.picking.cancel_shipment()
        self.assertFalse(self.picking.booking_locked)
        self.line.quantity = 10
        self.picking.partner_id = self.partner.copy({"name": "Someone Else"})
        self.picking.shipping_reference = "PO-123"

    def test_validated_delivery_not_locked(self):
        self.picking.button_validate()
        self.assertEqual(self.picking.state, "done")
        self.assertFalse(self.picking.booking_locked)

    def test_address_changed_after_booking(self):
        """The label goes to the booked address: validation stops if it changed."""
        self.partner.street = "2020 rue changée"
        with self.assertRaisesRegex(UserError, "address .* changed"):
            self.picking.button_validate()
        self.picking.cancel_shipment()
        self.picking.action_book_shipment()
        self.picking.button_validate()
        self.assertEqual(self.picking.state, "done")


class TestShippingReference(TestBookingCommon):
    def test_set_before_booking(self):
        picking = self.make_booked_picking()
        picking.shipping_reference = "PO-123"
        picking.action_book_shipment()
        self.assertEqual(picking.shipping_reference, "PO-123")
        picking.shipping_reference = "PO-123"  # unchanged: allowed while booked

    def test_not_copied(self):
        picking = self.make_booked_picking()
        picking.shipping_reference = "PO-123"
        self.assertFalse(picking.copy().shipping_reference)

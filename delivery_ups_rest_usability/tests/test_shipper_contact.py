from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import UPSUsabilityCommon


@tagged("post_install", "-at_install")
class TestShipperContact(UPSUsabilityCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.account = cls.env["res.partner"].create(
            {
                "name": "Vendor Account Inc.",
                "is_company": True,
                "street": "2 boulevard du Compte",
                "city": "Laval",
                "zip": "H7T 2Y5",
                "phone": "8005550199",
                "country_id": cls.env.ref("base.ca").id,
                "state_id": cls.env.ref("base.state_ca_qc").id,
            }
        )
        cls.ups_delivery.shipper_contact_id = cls.account

    def test_booking_sends_shipper_contact(self):
        shipment = self._sent_shipment(self._make_picking(self.canadian_partner))
        shipper = shipment["Shipper"]
        self.assertEqual(shipper["Name"], "Vendor Account Inc.")
        self.assertEqual(shipper["Phone"]["Number"], "8005550199")
        self.assertEqual(shipper["Address"]["City"], "Laval")
        self.assertEqual(shipper["ShipperNumber"], "mock")
        warehouse = self.env.company.partner_id
        self.assertEqual(shipment["ShipFrom"]["Address"]["City"], warehouse.city)

    def test_person_of_shipper_contact(self):
        """The contact's company is the shipper, the contact the person to reach."""
        person = self.env["res.partner"].create(
            {
                "name": "Shipping Desk",
                "parent_id": self.account.id,
                "type": "contact",
                "phone": "8005550100",
            }
        )
        self.ups_delivery.shipper_contact_id = person
        shipper = self._sent_shipment(self._make_picking(self.canadian_partner))[
            "Shipper"
        ]
        self.assertEqual(shipper["Name"], "Vendor Account Inc.")
        self.assertEqual(shipper["AttentionName"], "Shipping Desk")
        self.assertEqual(shipper["Phone"]["Number"], "8005550100")
        self.assertEqual(shipper["Address"]["City"], "Laval")

    def test_rate_sends_shipper_contact(self):
        shipment = self._sent_rate_shipment(self._make_order(self.canadian_partner))
        self.assertEqual(shipment["Shipper"]["Name"], "Vendor Account Inc.")

    def test_without_shipper_contact_company_sent(self):
        self.ups_delivery.shipper_contact_id = False
        shipment = self._sent_shipment(self._make_picking(self.canadian_partner))
        self.assertEqual(shipment["Shipper"]["Name"], self.env.company.partner_id.name)

    def test_incomplete_shipper_contact_refused(self):
        self.account.phone = False
        picking = self._make_picking(self.canadian_partner)
        with self.assertRaisesRegex(UserError, "shipper contact .* Phone"):
            self.ups_delivery.send_shipping(picking)
        result = self.ups_delivery.rate_shipment(
            self._make_order(self.canadian_partner)
        )
        self.assertFalse(result["success"])
        self.assertIn("Phone", result["error_message"])

from odoo.tests import TransactionCase


class TestShipperContact(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.carrier = cls.env["delivery.carrier"].create(
            {
                "name": "Shipper Carrier",
                "product_id": cls.env["product.product"]
                .create({"name": "Shipper Shipping", "type": "service"})
                .id,
            }
        )
        cls.company = cls.env.company

    def test_defaults_to_company(self):
        self.assertEqual(
            self.carrier._get_shipper_contact(self.company), self.company.partner_id
        )

    def test_carrier_contact(self):
        account = self.env["res.partner"].create(
            {"name": "Vendor Account", "is_company": True}
        )
        self.carrier.shipper_contact_id = account
        self.assertEqual(self.carrier._get_shipper_contact(self.company), account)

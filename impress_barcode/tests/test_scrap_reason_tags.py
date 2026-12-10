from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBarcodeScrapReasonTags(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.scrap_view = cls.env.ref("stock_barcode.scrap_product_selector")
        cls.product = cls.env["product.product"].create(
            {"name": "Scrap Reason Test Product", "is_storable": True}
        )
        cls.reason_tag = cls.env["stock.scrap.reason.tag"].create(
            {"name": "Barcode Test Damaged"}
        )

    def test_reason_tags_in_barcode_scrap_view(self):
        """The barcode scrap form must expose the scrap reason tags field."""
        arch = self.env["stock.scrap"].get_view(self.scrap_view.id, "form")["arch"]
        self.assertIn('name="scrap_reason_tag_ids"', arch)

    def test_reason_tags_saved_from_barcode_form(self):
        """Tags picked in the barcode scrap form are saved on the scrap."""
        with Form(self.env["stock.scrap"], view=self.scrap_view) as scrap_form:
            scrap_form.product_id = self.product
            scrap_form.scrap_qty = 1
            scrap_form.scrap_reason_tag_ids.add(self.reason_tag)
        self.assertEqual(scrap_form.record.scrap_reason_tag_ids, self.reason_tag)

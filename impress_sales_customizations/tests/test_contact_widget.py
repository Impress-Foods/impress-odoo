from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestContactWidgetCustomFields(TransactionCase):
    """The contact widget must render the custom partner fields only when they
    are requested in its "fields" option, and must offer them in its options."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.widget = cls.env["ir.qweb.field.contact"]
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Widget customer",
                "duns_number": "123456789",
                "company_registry": "CR-42",
            }
        )

    def _render(self, partner, fields):
        return str(self.widget.value_to_html(partner, {"fields": fields}))

    def test_duns_number_rendered_when_requested(self):
        self.assertIn("123456789", self._render(self.partner, ["name", "duns_number"]))

    def test_duns_number_hidden_when_not_requested(self):
        self.assertNotIn("123456789", self._render(self.partner, ["name", "address"]))

    def test_company_registry_rendered_when_requested(self):
        self.assertIn("CR-42", self._render(self.partner, ["company_registry"]))

    def test_empty_custom_fields_not_rendered(self):
        partner = self.env["res.partner"].create({"name": "No registry"})
        html = self._render(partner, ["duns_number", "company_registry"])
        self.assertNotIn("D-U-N-S", html)

    def test_empty_recordset_renders_nothing(self):
        html = self.widget.value_to_html(
            self.env["res.partner"], {"fields": ["duns_number", "company_registry"]}
        )
        self.assertFalse(html)

    def test_us_partner_tax_id_labelled_ein(self):
        # The label is per-database configuration, so set it for this test only.
        us = self.env.ref("base.us")
        us.vat_label = "EIN"
        partner = self.env["res.partner"].create(
            {
                "name": "US buyer",
                "country_id": us.id,
                "vat": "12-3456789",
            }
        )
        html = self._render(partner, ["vat"])
        self.assertIn("EIN", html)
        self.assertIn("12-3456789", html)

    def test_options_offer_custom_fields(self):
        options = self.widget.get_available_options()
        names = {field["field_name"] for field in options["fields"]["params"]["params"]}
        self.assertTrue({"duns_number", "company_registry", "name"} <= names)

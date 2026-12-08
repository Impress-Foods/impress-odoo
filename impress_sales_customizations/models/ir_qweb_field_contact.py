from odoo import api, models


class IrQwebFieldContact(models.AbstractModel):
    """Offer the custom contact fields in the editor options of the contact widget.

    The rendering itself is done by the template extension in
    report/contact_widget_templates.xml (it extends the base.contact template).
    This override only adds the field names to the list of accepted values for
    the "fields" option, so they are discoverable in the UI.
    Overrides ir.qweb.field.contact.get_available_options() from the base module.
    """

    _inherit = "ir.qweb.field.contact"

    @api.model
    def get_available_options(self) -> dict:
        options = super().get_available_options()
        fields_option = options["fields"]
        fields_option["params"]["params"] = [
            *fields_option["params"]["params"],
            {"field_name": "duns_number", "label": self.env._("D-U-N-S Number")},
            {"field_name": "company_registry", "label": self.env._("Company ID")},
        ]
        return options

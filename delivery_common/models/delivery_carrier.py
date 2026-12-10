from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.base.models.res_company import ResCompany
from odoo.addons.base.models.res_partner import ResPartner


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    confirmation_template_id = fields.Many2one("mail.template")
    send_confirmation_email = fields.Boolean()

    book_before_validation = fields.Boolean(
        copy=False,
        help="Book the shipment with the carrier from the delivery, before it is "
        "validated, and validate it when the carrier picks it up. The delivery is "
        "locked while it is booked, and cannot be validated without being booked.",
    )
    shipper_contact_id = fields.Many2one(
        "res.partner",
        string="Shipper Contact",
        help="Sent to the carrier as the shipper instead of the company, such as "
        "the vendor account of a customer. Its company is the shipper's name, the "
        "contact itself the person to reach, with its address and phone.",
    )

    @api.constrains("book_before_validation", "integration_level")
    def _check_book_before_validation(self) -> None:
        for carrier in self:
            if (
                carrier.book_before_validation
                and carrier.integration_level != "rate_and_ship"
            ):
                raise ValidationError(
                    self.env._(
                        "The delivery method %(carrier)s only gets rates: it cannot "
                        "book shipments before validation.",
                        carrier=carrier.display_name,
                    )
                )

    def _get_provider(self):
        self.ensure_one()
        return None

    def _get_shipper_contact(self, company: ResCompany) -> ResPartner:
        """The contact sent as the shipper: this carrier's, or the company's.

        Connectors take the shipper's name from the contact's company and the
        person to reach from the contact itself, with its address and phone.
        """
        self.ensure_one()
        return self.shipper_contact_id or company.partner_id

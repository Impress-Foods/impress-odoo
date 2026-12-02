from odoo import api, fields, models
from odoo.exceptions import ValidationError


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

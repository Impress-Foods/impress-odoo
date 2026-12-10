from odoo import fields, models


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    costco_shipping_method = fields.Char(
        help="Costco's code for this carrier and service, for example UPSN_CG. An "
        "order from Costco takes the delivery method with the code it asks for "
        "(TD505 of the 850), and the shipment confirmation repeats it. Rithum "
        "supplies the list.",
    )

    _costco_shipping_method_unique = models.Constraint(
        "UNIQUE(costco_shipping_method)",
        "Two delivery methods cannot have the same Costco shipping method: an "
        "order from Costco takes the one with the code it asks for.",
    )

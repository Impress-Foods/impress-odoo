from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    duns_number = fields.Char(string="D-U-N-S Number")

from odoo import models

from ..tools.tools import records_changing

# What a package of a booked delivery cannot change: it was sent to the carrier
LOCKED_PACKAGE_FIELDS = frozenset({"shipping_weight", "package_type_id"})


class StockPackage(models.Model):
    _inherit = "stock.package"

    def write(self, vals: dict) -> bool:
        """Extends stock.package.write: the weight and size booked stay."""
        changing = records_changing(self, vals, LOCKED_PACKAGE_FIELDS)
        if changing:
            lines = self.env["stock.move.line"].search(
                [("result_package_id", "in", changing.ids)]
            )
            lines.picking_id._check_booking_lock()
        return super().write(vals)

from odoo import api, models

from ..tools.tools import records_changing

# What a move line of a booked delivery cannot change: it was sent to the carrier
LOCKED_MOVE_LINE_FIELDS = frozenset(
    {
        "quantity",
        "product_id",
        "product_uom_id",
        "lot_id",
        "package_id",
        "result_package_id",
        "picked",
    }
)


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    @api.model_create_multi
    def create(self, vals_list: list[dict]) -> "StockMoveLine":
        """Extends stock.move.line.create: no new line in a booked delivery."""
        lines = super().create(vals_list)
        lines.picking_id._check_booking_lock()
        return lines

    def write(self, vals: dict) -> bool:
        """Extends stock.move.line.write: a booked delivery keeps what was booked."""
        changing = records_changing(self, vals, LOCKED_MOVE_LINE_FIELDS)
        changing.picking_id._check_booking_lock()
        return super().write(vals)

    def unlink(self) -> bool:
        """Extends stock.move.line.unlink: not from a booked delivery.

        Unreserving and cancelling remove the lines, so this also stops them.
        """
        self.picking_id._check_booking_lock()
        return super().unlink()

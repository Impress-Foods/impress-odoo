from odoo import api, models

from ..tools.tools import records_changing

# What a move of a booked delivery cannot change: it was sent to the carrier
LOCKED_MOVE_FIELDS = frozenset(
    {"product_id", "product_uom_qty", "product_uom", "quantity", "picking_id", "picked"}
)


class StockMove(models.Model):
    _inherit = "stock.move"

    @api.model_create_multi
    def create(self, vals_list: list[dict]) -> "StockMove":
        """Extends stock.move.create: no new move in a booked delivery."""
        moves = super().create(vals_list)
        moves.picking_id._check_booking_lock()
        return moves

    def write(self, vals: dict) -> bool:
        """Extends stock.move.write: a booked delivery keeps what was booked."""
        records_changing(
            self, vals, LOCKED_MOVE_FIELDS
        ).picking_id._check_booking_lock()
        result = super().write(vals)
        if "picking_id" in vals:  # moved into a booked delivery
            self.picking_id._check_booking_lock()
        return result

    def unlink(self) -> bool:
        """Extends stock.move.unlink: not from a booked delivery."""
        self.picking_id._check_booking_lock()
        return super().unlink()

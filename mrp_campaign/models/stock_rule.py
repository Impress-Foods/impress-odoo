from odoo import models

from odoo.addons.stock.models.stock_move import StockMove


class StockRule(models.Model):
    _inherit = "stock.rule"

    def _run_push(self, move: StockMove) -> StockMove | None:
        """Extends stock.rule._run_push: the next step takes the promises.

        Transparent rules change the move in place, and push the next one through
        a nested call that already carries the promises.
        """
        new_move = super()._run_push(move)
        if new_move and self.auto != "transparent":
            new_move._take_campaign_promises(move, new_move.product_uom_qty)
        return new_move

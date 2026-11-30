from odoo import api, fields, models
from odoo.fields import Domain

from odoo.addons.stock.models.stock_move import StockMove as StockMoveBase


class StockMove(models.Model):
    _inherit = "stock.move"

    sale_customer_ref = fields.Char(
        string="Customer Reference", related="sale_line_id.order_id.client_order_ref"
    )
    campaign_split_from_id = fields.Many2one(
        "stock.move",
        string="Split From (Campaign)",
        copy=False,
        readonly=True,
        index="btree_not_null",
        help="Move this one was split from while promised to a campaign.",
    )

    @api.model_create_multi
    def create(self, vals_list: list[dict]) -> StockMoveBase:
        """Extends stock.move.create: the split remainder takes its promises."""
        moves = super().create(vals_list)
        for move in moves.filtered("campaign_split_from_id"):
            move._take_excess_campaign_promises()
        return moves

    def _split(self, qty: float, restrict_partner_id=False) -> list[dict]:
        """Extends stock.move._split, which returns vals its callers create later.

        Only moves promised to a campaign are tagged.
        """
        vals_list = super()._split(qty, restrict_partner_id=restrict_partner_id)
        if vals_list and self._get_campaign_targets():
            for vals in vals_list:
                vals["campaign_split_from_id"] = self.id
        return vals_list

    def _get_campaign_targets(self):
        """Targets promised on this move.

        Sudo: transfers are validated by users without manufacturing access.
        """
        self.ensure_one()
        return (
            self.env["mrp.campaign.demand.target"]
            .sudo()
            .search(
                Domain("target_model", "=", "stock.move")
                & Domain("target_id", "=", self.id)
            )
        )

    def _take_excess_campaign_promises(self) -> None:
        """Take over the promises the origin move can no longer cover.

        Promises are in the UoM of their move and stay on the same demand, so the
        total planned by the campaign does not change.
        """
        self.ensure_one()
        origin = self.campaign_split_from_id
        targets = origin._get_campaign_targets()
        excess = min(
            sum(targets.mapped("promised_qty")) - origin.product_uom_qty,
            self.product_uom._compute_quantity(
                self.product_uom_qty, origin.product_uom, round=False
            ),
        )
        for target in targets.sorted("id", reverse=True):
            if origin.product_uom.compare(excess, 0.0) <= 0:
                break
            moved_qty = min(target.promised_qty, excess)
            excess -= moved_qty
            self._take_campaign_promise(target, moved_qty)

    def _take_campaign_promise(self, target, qty: float) -> None:
        self.ensure_one()
        origin = self.campaign_split_from_id
        remaining_qty = target.promised_qty - qty
        values = {
            "target_id": self.id,
            "promised_qty": origin.product_uom._compute_quantity(
                qty, self.product_uom, rounding_method="HALF-UP"
            ),
        }
        if origin.product_uom.compare(remaining_qty, 0.0) <= 0:
            target.write(values)
        else:
            target.copy(values)
            target.promised_qty = remaining_qty

    @api.model
    def _get_qty_to_fulfill_by_moves(self, moves) -> dict[int, float]:
        """Batch compute qty_to_fulfill for a recordset of moves.

        Returns a dict mapping move_id -> qty_to_fulfill (product_uom_qty - promised).
        """
        result = {m.id: m.product_uom_qty for m in moves}

        if not moves:
            return result

        domain = Domain("target_model", "=", "stock.move") & Domain(
            "target_id", "in", moves.ids
        )

        # returns [(target_id, promised_qty)]
        groups = self.env["mrp.campaign.demand.target"]._read_group(
            domain=domain,
            groupby=["target_id"],
            aggregates=["promised_qty:sum"],
            order="target_id",
        )

        for group in groups:
            target_id = group[0]
            if isinstance(target_id, list | tuple):
                target_id = target_id[0]
            if target_id in result:
                result[target_id] -= group[1]
        return result

    def _get_qty_to_fulfill(self) -> float:
        self.ensure_one()
        return self._get_qty_to_fulfill_by_moves(self)[self.id]

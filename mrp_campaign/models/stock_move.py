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
        """Active targets promised on this move.

        Sudo: transfers are validated by users without manufacturing access.
        """
        self.ensure_one()
        targets = self.env["mrp.campaign.demand.target"].sudo()
        return targets.search(targets._get_active_domain(self))

    def _take_excess_campaign_promises(self) -> None:
        """Take over the promises the origin move can no longer cover."""
        self.ensure_one()
        origin = self.campaign_split_from_id
        targets = origin._get_campaign_targets()
        self._take_campaign_promises(
            origin, sum(targets.mapped("promised_qty")) - origin.product_uom_qty
        )

    def _take_campaign_promises(self, origin: StockMoveBase, qty: float) -> None:
        """Take over up to qty of the promises of origin, latest first.

        Promises are in the UoM of their move and stay on the same demand, so the
        total planned by the campaign does not change.
        """
        self.ensure_one()
        uom = origin.product_uom
        qty = min(
            qty,
            self.product_uom._compute_quantity(self.product_uom_qty, uom, round=False),
        )
        for target in origin._get_campaign_targets().sorted("id", reverse=True):
            if uom.compare(qty, 0.0) <= 0:
                break
            moved_qty = min(target.promised_qty, qty)
            qty -= moved_qty
            self._take_campaign_promise(target, moved_qty, uom)

    def _take_campaign_promise(self, target, qty: float, uom) -> None:
        self.ensure_one()
        remaining_qty = target.promised_qty - qty
        values = {
            "target_id": self.id,
            "promised_qty": uom._compute_quantity(
                qty, self.product_uom, rounding_method="HALF-UP"
            ),
        }
        if uom.compare(remaining_qty, 0.0) <= 0:
            target.write(values)
        else:
            target.copy(values)
            target.promised_qty = remaining_qty

    def _merge_moves_fields(self) -> dict:
        """Extends stock.move._merge_moves_fields.

        Core keeps the first move and unlinks the others, so it takes all their
        promises. Merged moves always share the same UoM.
        """
        res = super()._merge_moves_fields()
        self.env["mrp.campaign.demand.target"].sudo().search(
            Domain("target_model", "=", "stock.move")
            & Domain("target_id", "in", self[1:].ids)
        ).write({"target_id": self[:1].id})
        return res

    @api.model
    def _get_qty_to_fulfill_by_moves(self, moves) -> dict[int, float]:
        """Batch compute qty_to_fulfill for a recordset of moves.

        Returns a dict mapping move_id -> qty_to_fulfill (product_uom_qty - promised).
        """
        promised = self.env["mrp.campaign.demand.target"]._get_promised_qty_by_source(
            moves
        )
        return {
            move.id: move.product_uom_qty - promised.get(move.id, 0.0) for move in moves
        }

    def _get_qty_to_fulfill(self) -> float:
        self.ensure_one()
        return self._get_qty_to_fulfill_by_moves(self)[self.id]

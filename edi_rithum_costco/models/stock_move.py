from odoo import models


class StockMove(models.Model):
    _inherit = "stock.move"

    def _get_new_picking_values(self) -> dict:
        """Extends stock.move._get_new_picking_values.

        A Costco delivery carries the PO number as its shipping reference, which
        the carrier prints on the label (Costco requires it), and the delivery
        method chosen for the order: stock_delivery passes it on only through
        routes that propagate the carrier.
        """
        vals = super()._get_new_picking_values()
        order = self.sale_line_id.order_id[:1]
        if not order._costco_is_order():
            return vals
        vals["shipping_reference"] = order.client_order_ref
        if order.carrier_id and not vals.get("carrier_id"):
            vals["carrier_id"] = order.carrier_id.id
        return vals

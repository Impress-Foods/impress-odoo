from odoo import models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _get_fields_stock_barcode(self) -> list[str]:
        return super()._get_fields_stock_barcode() + ["origin"]

    def _get_stock_barcode_data(self) -> dict:
        """Extend `stock_barcode`'s data with the locations of the moves.

        The base method only sends the picking's locations (and their
        children) and those of the move lines, as it never reads a move's
        location. This module sends `stock.move.location_dest_id` and the
        client resolves it from the cache, so a move going elsewhere (e.g. a
        scrap made from the picking, whose move line isn't linked to the
        picking) would make the client fail to load the picking.
        """
        data = super()._get_stock_barcode_data()
        location_records = data["records"]["stock.location"]
        known_ids = {location["id"] for location in location_records}
        moves = self.move_ids
        missing_locations = (moves.location_id | moves.location_dest_id).filtered(
            lambda location: location.id not in known_ids
        )
        if missing_locations:
            location_records += missing_locations.read(
                missing_locations._get_fields_stock_barcode(), load=False
            )
        return data

    def action_open_picking_backend_form(self) -> dict:
        self.ensure_one()
        view = self.env.ref("stock.view_picking_form")
        return {
            "name": self.env._("Open picking"),
            "type": "ir.actions.act_window",
            "res_model": "stock.picking",
            "view_mode": "form",
            "views": [(view.id, "form")],
            "res_id": self.id,
        }

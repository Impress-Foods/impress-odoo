from odoo import Command
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestGs1LotScan(HttpCase):
    def test_hoot(self) -> None:
        """Run the module's Hoot suite along with its Python tests."""
        self.browser_js(
            "/web/tests?headless&loglevel=2&preset=desktop&timeout=15000"
            "&filter=%40impress_barcode",
            "",
            "",
            login="admin",
            timeout=300,
            success_signal="[HOOT] Test suite succeeded",
        )

    def test_homonym_lot(self) -> None:
        """Scanning a lot that shares its name with the lot reserved for another
        product saves the right `lot_id`, and the transfer can be validated."""
        company = self.env["res.company"].create({"name": "GS1 Lot Company"})
        admin = self.env.ref("base.user_admin")
        admin.write(
            {
                "company_ids": [Command.link(company.id)],
                "company_id": company.id,
                "group_ids": [
                    Command.link(self.env.ref("stock.group_stock_manager").id),
                    Command.link(self.env.ref("stock.group_production_lot").id),
                ],
            }
        )
        env = self.env(user=admin, context={"allowed_company_ids": company.ids})
        company.nomenclature_id = self.env.ref(
            "barcodes_gs1_nomenclature.default_gs1_nomenclature"
        )
        warehouse = env["stock.warehouse"].search(
            [("company_id", "=", company.id)], limit=1
        )
        picking_type = warehouse.out_type_id
        picking_type.write({"use_create_lots": False, "use_existing_lots": True})
        stock = warehouse.lot_stock_id
        customers = env.ref("stock.stock_location_customers")
        products = env["product.product"].create(
            [
                {
                    "name": f"GS1 {barcode}",
                    "barcode": barcode,
                    "is_storable": True,
                    "tracking": "lot",
                }
                for barcode in ("00000000000017", "00000000000024")
            ]
        )
        lots = env["stock.lot"].create(
            [
                {"name": "26123", "product_id": product.id, "company_id": company.id}
                for product in products
            ]
        )
        # The second product's lot isn't reserved, hence not cached on loading.
        env["stock.quant"]._update_available_quantity(
            products[0], stock, 1, lot_id=lots[0]
        )
        reserved_lot = env["stock.lot"].create(
            {
                "name": "RESERVED",
                "product_id": products[1].id,
                "company_id": company.id,
            }
        )
        env["stock.quant"]._update_available_quantity(
            products[1], stock, 1, lot_id=reserved_lot
        )
        picking = env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": stock.id,
                "location_dest_id": customers.id,
                "move_ids": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_uom_qty": 1,
                            "location_id": stock.id,
                            "location_dest_id": customers.id,
                        }
                    )
                    for product in products
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()
        self.assertEqual(picking.move_line_ids.lot_id, lots[0] | reserved_lot)
        env["stock.quant"]._update_available_quantity(
            products[1], stock, 1, lot_id=lots[1]
        )

        self.start_tour(
            f"/odoo/{picking.id}/action-stock_barcode."
            "stock_barcode_picking_client_action",
            "impress_barcode_gs1_homonym_lot",
            login="admin",
        )

        self.assertEqual(picking.state, "done")
        self.assertEqual(
            picking.move_line_ids.mapped(lambda line: (line.product_id, line.lot_id)),
            [(lot.product_id, lot) for lot in lots],
        )

from .test_common import CampaignCase, CampaignDirectCase


class TestStockMove(CampaignCase):
    def test_sale_customer_ref(self) -> None:
        """Test that sale_customer_ref correctly extracts
        client_order_ref from sale order."""
        move = self.env["stock.move"].create(
            {
                "product_id": self.end_prod_a_red.id,
                "product_uom_qty": 10.0,
                "location_id": self.stock_location.id,
                "location_dest_id": self.stock_location.id,
            }
        )

        self.assertEqual(move.sale_customer_ref, False)

        if "sale_line_id" in self.env["stock.move"]:
            partner = self.env["res.partner"].create({"name": "Test Customer"})
            sale_order = self.env["sale.order"].create(
                {
                    "partner_id": partner.id,
                    "client_order_ref": "PO-12345",
                }
            )
            sale_line = self.env["sale.order.line"].create(
                {
                    "order_id": sale_order.id,
                    "product_id": self.end_prod_a_red.id,
                    "product_uom_qty": 10.0,
                }
            )
            move.sale_line_id = sale_line
            self.assertEqual(move.sale_customer_ref, "PO-12345")

    def test_get_qty_to_fulfill_single(self) -> None:
        QTY = 100.0
        move = self.env["stock.move"].create(
            {
                "product_id": self.bulk_material.id,
                "product_uom_qty": QTY,
                "location_id": self.stock_location.id,
                "location_dest_id": self.stock_location.id,
                "state": "waiting",
            }
        )

        campaign = self.create_campaign(self.bulk_material)

        demand = self.env["mrp.campaign.demand"].create(
            {"product_id": self.bulk_material.id, "campaign_id": campaign.id}
        )

        self.assertEqual(move._get_qty_to_fulfill(), QTY)

        target = self.env["mrp.campaign.demand.target"].create(
            {"demand_id": demand.id, "promised_qty": QTY, "target_id": move.id}
        )
        self.assertEqual(target.workflow_type, "direct")
        self.assertEqual(target.target_model, "stock.move")

        self.assertEqual(move._get_qty_to_fulfill(), 0)

    def test_get_qty_to_fulfill_batch(self) -> None:
        QTY = 100.0
        move_a = self.env["stock.move"].create(
            {
                "product_id": self.bulk_material.id,
                "product_uom_qty": QTY,
                "location_id": self.stock_location.id,
                "location_dest_id": self.stock_location.id,
                "state": "waiting",
            }
        )
        move_b = self.env["stock.move"].create(
            {
                "product_id": self.bulk_material.id,
                "product_uom_qty": QTY,
                "location_id": self.stock_location.id,
                "location_dest_id": self.stock_location.id,
                "state": "waiting",
            }
        )

        campaign = self.create_campaign(self.bulk_material)
        demand = self.env["mrp.campaign.demand"].create(
            {"product_id": self.bulk_material.id, "campaign_id": campaign.id}
        )

        # move_a gets partial promise, move_b gets full promise
        self.env["mrp.campaign.demand.target"].create(
            {"demand_id": demand.id, "promised_qty": QTY / 2, "target_id": move_a.id}
        )
        self.env["mrp.campaign.demand.target"].create(
            {"demand_id": demand.id, "promised_qty": QTY, "target_id": move_b.id}
        )

        both_moves = move_a | move_b
        result = self.env["stock.move"]._get_qty_to_fulfill_by_moves(both_moves)

        self.assertEqual(result[move_a.id], QTY / 2)
        self.assertEqual(result[move_b.id], 0)

        # Empty recordset returns empty dict
        self.assertEqual(
            self.env["stock.move"]._get_qty_to_fulfill_by_moves(self.env["stock.move"]),
            {},
        )
        QTY = 100.0
        move = self.env["stock.move"].create(
            {
                "product_id": self.bulk_material.id,
                "product_uom_qty": QTY,
                "location_id": self.stock_location.id,
                "location_dest_id": self.stock_location.id,
                "state": "waiting",
            }
        )

        self.assertEqual(move._get_qty_to_fulfill(), QTY)

        campaign_1 = self.create_campaign(self.bulk_material)

        demand_1 = self.env["mrp.campaign.demand"].create(
            {"product_id": self.bulk_material.id, "campaign_id": campaign_1.id}
        )

        self.env["mrp.campaign.demand.target"].create(
            {"demand_id": demand_1.id, "promised_qty": QTY / 2, "target_id": move.id}
        )

        self.assertEqual(move._get_qty_to_fulfill(), QTY / 2)

        campaign_2 = self.create_campaign(self.bulk_material)

        demand_2 = self.env["mrp.campaign.demand"].create(
            {"product_id": self.bulk_material.id, "campaign_id": campaign_2.id}
        )
        self.env["mrp.campaign.demand.target"].create(
            {"demand_id": demand_2.id, "promised_qty": QTY / 2, "target_id": move.id}
        )

        self.assertEqual(move._get_qty_to_fulfill(), 0)


class TestStockMoveSplit(CampaignDirectCase):
    def _create_promised_move(self, promises, qty=10.0, uom=None):
        product = self.int_prod_x_red
        move = self.env["stock.move"].create(
            {
                "product_id": product.id,
                "product_uom_qty": qty,
                "product_uom": (uom or product.uom_id).id,
                "location_id": self.stock_location.id,
                "location_dest_id": self.env.ref("stock.stock_location_customers").id,
            }
        )
        move._action_confirm(merge=False)
        campaign = self.create_campaign(self.bulk_material)
        demand = self.env["mrp.campaign.demand"].create(
            {"product_id": product.id, "campaign_id": campaign.id}
        )
        for promise in promises:
            self.env["mrp.campaign.demand.target"].create(
                {
                    "demand_id": demand.id,
                    "target_id": move.id,
                    "promised_qty": promise,
                }
            )
        return move, demand

    def _split_move(self, move, qty):
        new_move = self.env["stock.move"].create(move._split(qty))
        new_move._action_confirm(merge=False)
        return new_move

    def _get_promised(self, move):
        return sum(
            self.env["mrp.campaign.demand.target"]
            .search([("target_model", "=", "stock.move"), ("target_id", "=", move.id)])
            .mapped("promised_qty")
        )

    def test_split_moves_full_promise(self):
        move, demand = self._create_promised_move([10.0])
        backorder = self._split_move(move, 6.0)
        self.assertEqual(self._get_promised(move), 4.0)
        self.assertEqual(self._get_promised(backorder), 6.0)
        self.assertEqual(backorder._get_qty_to_fulfill(), 0.0)
        self.assertEqual(demand.target_qty, 10.0)

    def test_split_moves_only_excess_promise(self):
        move, demand = self._create_promised_move([6.0])
        backorder = self._split_move(move, 6.0)
        self.assertEqual(self._get_promised(move), 4.0)
        self.assertEqual(backorder._get_qty_to_fulfill(), 4.0)
        self.assertEqual(demand.target_qty, 6.0)

    def test_split_keeps_covered_promise(self):
        move, _demand = self._create_promised_move([3.0])
        backorder = self._split_move(move, 6.0)
        self.assertEqual(self._get_promised(move), 3.0)
        self.assertEqual(self._get_promised(backorder), 0.0)

    def test_split_across_targets_moves_latest_first(self):
        move, demand = self._create_promised_move([5.0, 5.0])
        first, second = demand.target_ids.sorted("id")
        backorder = self._split_move(move, 6.0)
        self.assertEqual(second.target_id, backorder.id)
        self.assertEqual(first.promised_qty, 4.0)
        self.assertEqual(self._get_promised(backorder), 6.0)
        self.assertEqual(demand.target_qty, 10.0)

    def test_split_chain(self):
        move, demand = self._create_promised_move([10.0])
        backorder = self._split_move(move, 6.0)
        second_backorder = self._split_move(backorder, 2.0)
        self.assertEqual(self._get_promised(backorder), 4.0)
        self.assertEqual(self._get_promised(second_backorder), 2.0)
        self.assertEqual(demand.target_qty, 10.0)

    def test_split_without_promise(self):
        move, _demand = self._create_promised_move([])
        backorder = self._split_move(move, 6.0)
        self.assertEqual(backorder._get_qty_to_fulfill(), 6.0)

    def test_split_converts_promise_when_uom_changes(self):
        dozen = self.env.ref("uom.product_uom_dozen")
        move, _demand = self._create_promised_move([1.0], qty=1.0, uom=dozen)
        # 5 units cannot be expressed exactly in dozens: core falls back to units.
        backorder = self._split_move(move, 5.0)
        self.assertEqual(backorder.product_uom, self.int_prod_x_red.uom_id)
        self.assertAlmostEqual(self._get_promised(backorder), 5.0, places=1)

    def test_copy_of_split_move_does_not_take_promise(self):
        move, _demand = self._create_promised_move([10.0])
        backorder = self._split_move(move, 6.0)
        self.assertFalse(backorder.copy().campaign_split_from_id)

    def test_partial_delivery_by_stock_user(self):
        """Validating a delivery requires no campaign access."""
        move, demand = self._create_promised_move([10.0])
        self.env["stock.quant"]._update_available_quantity(
            move.product_id, self.stock_location, 4.0
        )
        user = self.env["res.users"].create(
            {
                "name": "Stock only",
                "login": "campaign_stock_only",
                "group_ids": [(6, 0, [self.env.ref("stock.group_stock_user").id])],
            }
        )
        move.quantity = 4.0
        move.picked = True
        move.with_user(user)._action_done()
        backorder = self.env["stock.move"].search(
            [("campaign_split_from_id", "=", move.id)]
        )
        self.assertEqual(move.state, "done")
        self.assertEqual(backorder.product_uom_qty, 6.0)
        self.assertEqual(self._get_promised(backorder), 6.0)
        self.assertEqual(demand.target_qty, 10.0)

    def test_cancelled_campaign_releases_promise(self):
        move, demand = self._create_promised_move([10.0])
        self.assertEqual(move._get_qty_to_fulfill(), 0.0)
        demand.campaign_id.state = "cancel"
        self.assertEqual(move._get_qty_to_fulfill(), 10.0)

    def test_promise_without_campaign_is_active(self):
        move, demand = self._create_promised_move([10.0])
        demand.campaign_id = False
        # Without campaign there is no workflow: only the target model remains.
        demand.target_ids.target_model = "stock.move"
        self.assertEqual(move._get_qty_to_fulfill(), 0.0)

    def test_split_ignores_cancelled_campaign(self):
        """The live promise moves, even when a cancelled one is more recent."""
        move, demand = self._create_promised_move([10.0])
        cancelled = self.create_campaign(self.bulk_material)
        cancelled_demand = self.env["mrp.campaign.demand"].create(
            {"product_id": move.product_id.id, "campaign_id": cancelled.id}
        )
        self.env["mrp.campaign.demand.target"].create(
            {
                "demand_id": cancelled_demand.id,
                "target_id": move.id,
                "promised_qty": 10.0,
            }
        )
        cancelled.state = "cancel"
        backorder = self._split_move(move, 6.0)
        self.assertEqual(backorder._get_qty_to_fulfill(), 0.0)
        self.assertEqual(cancelled_demand.target_ids.target_id, move.id)
        self.assertEqual(demand.target_qty, 10.0)


class TestStockMovePush(CampaignDirectCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].create(
            {"name": "Two Steps", "code": "TWOS", "delivery_steps": "pick_ship"}
        )
        cls.product = cls.int_prod_x_red
        cls.env["stock.quant"]._update_available_quantity(
            cls.product, cls.warehouse.lot_stock_id, 100.0
        )
        cls.order = cls.env["sale.order"].create(
            {
                "partner_id": cls.env["res.partner"].create({"name": "Customer"}).id,
                "warehouse_id": cls.warehouse.id,
                "order_line": [
                    (0, 0, {"product_id": cls.product.id, "product_uom_qty": 10.0})
                ],
            }
        )
        cls.order.action_confirm()
        cls.pick = cls.order.order_line.move_ids
        cls.campaign = cls.create_campaign(cls.bulk_material)
        cls.demand = cls.env["mrp.campaign.demand"].create(
            {"product_id": cls.product.id, "campaign_id": cls.campaign.id}
        )

    def _promise(self, qty):
        return self.env["mrp.campaign.demand.target"].create(
            {
                "demand_id": self.demand.id,
                "target_id": self.pick.id,
                "promised_qty": qty,
            }
        )

    def _process_move(self, move, qty):
        move.quantity = qty
        move.picked = True
        move._action_done()

    def _get_open_moves(self):
        return self.order.order_line.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        )

    def _get_remaining_qty(self):
        moves = self._get_open_moves()
        return sum(moves._get_qty_to_fulfill_by_moves(moves).values())

    def test_push_carries_promise_to_delivery(self):
        target = self._promise(10.0)
        self._process_move(self.pick, 10.0)
        delivery = self._get_open_moves()
        self.assertEqual(delivery.location_dest_usage, "customer")
        self.assertEqual(target.target_id, delivery.id)
        self.assertEqual(self._get_remaining_qty(), 0.0)
        self.assertEqual(self.demand.target_qty, 10.0)

    def test_push_carries_partial_promise(self):
        self._promise(6.0)
        self._process_move(self.pick, 10.0)
        self.assertEqual(self._get_remaining_qty(), 4.0)

    def test_partial_picks_merged_in_one_delivery(self):
        """Core merges the second delivery move in the first and unlinks it."""
        self._promise(10.0)
        self._process_move(self.pick, 4.0)
        self.assertEqual(self._get_remaining_qty(), 0.0)
        backorder = self._get_open_moves().filtered(
            lambda m: m.location_dest_usage != "customer"
        )
        self._process_move(backorder, 6.0)
        delivery = self._get_open_moves()
        self.assertEqual(len(delivery), 1)
        self.assertEqual(delivery.product_uom_qty, 10.0)
        self.assertEqual(self._get_remaining_qty(), 0.0)
        self.assertTrue(all(t._get_target().exists() for t in self.demand.target_ids))
        self.assertEqual(self.demand.target_qty, 10.0)

    def test_push_without_promise(self):
        self._process_move(self.pick, 10.0)
        self.assertEqual(self._get_remaining_qty(), 10.0)

    def test_push_keeps_cancelled_campaign_promise(self):
        target = self._promise(10.0)
        self.campaign.state = "cancel"
        self._process_move(self.pick, 10.0)
        self.assertEqual(target.target_id, self.pick.id)
        self.assertEqual(self._get_remaining_qty(), 10.0)

    def test_push_carries_no_more_than_pushed(self):
        """Without backorder, the promise on the abandoned quantity stays behind."""
        self._promise(10.0)
        self.pick.quantity = 4.0
        self.pick.picked = True
        self.pick._action_done(cancel_backorder=True)
        delivery = self._get_open_moves()
        self.assertEqual(delivery._get_qty_to_fulfill(), 0.0)
        self.assertEqual(self.demand.target_qty, 10.0)

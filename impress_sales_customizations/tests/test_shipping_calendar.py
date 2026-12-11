from datetime import date, datetime, timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import TransactionCase

TZ = "America/Toronto"  # UTC-5 in December


@tagged("post_install", "-at_install")
class TestShippingCalendar(TransactionCase):
    """sale.order.shipping_date: follows the earliest open delivery, then the
    actual delivery date, then the commitment date; moving it (calendar drag
    and drop) reschedules the commitment date and the open deliveries."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.partner_id.tz = TZ
        cls.env.company.security_lead = 0.0
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.warehouse.partner_id.tz = TZ
        cls.product = cls.env["product.product"].create(
            {
                "name": "Shipping calendar product",
                "type": "consu",
                "is_storable": True,
            }
        )
        cls.env["stock.quant"]._update_available_quantity(
            cls.product, cls.warehouse.lot_stock_id, 1000.0
        )
        cls.partner = cls.env["res.partner"].create(
            {"name": "Shipping calendar customer"}
        )

    def _create_order(self, qty=10.0, confirm=True, **values):
        order = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "warehouse_id": self.warehouse.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "product_uom_qty": qty,
                            "price_unit": 1.0,
                        }
                    )
                ],
                **values,
            }
        )
        if confirm:
            order.action_confirm()
        return order

    def _delivery(self, order):
        return order._get_open_outgoing_pickings()

    def _ship(self, picking, qty=None):
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty if qty is None else qty
        picking.move_ids.picked = True
        res = picking.button_validate()
        wizard_model = isinstance(res, dict) and res.get("res_model")
        if wizard_model == "stock.backorder.confirmation":
            wizard = (
                self.env["stock.backorder.confirmation"]
                .with_context(**res["context"])
                .create({})
            )
            wizard.process()

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------

    def test_quotation_uses_commitment_date_in_local_day(self):
        # 03:00 UTC on the 10th is 22:00 on the 9th in Toronto.
        order = self._create_order(
            confirm=False, commitment_date=datetime(2026, 12, 10, 3, 0)
        )
        self.assertFalse(order.picking_ids)
        self.assertEqual(order.shipping_date, date(2026, 12, 9))

    def test_no_date_at_all(self):
        order = self._create_order(confirm=False)
        self.assertFalse(order.shipping_date)
        # Empty recordsets go through every compute without failing.
        empty = self.env["sale.order"]
        empty._compute_shipping_date()
        empty._compute_shipping_is_late()
        empty._compute_shipping_color()

    def test_confirmed_order_follows_rescheduled_delivery(self):
        order = self._create_order(commitment_date=datetime(2026, 12, 10, 15, 0))
        self.assertEqual(order.shipping_date, date(2026, 12, 10))
        # The warehouse overrides the commitment date on the delivery.
        self._delivery(order).scheduled_date = datetime(2026, 12, 14, 15, 0)
        self.assertEqual(order.shipping_date, date(2026, 12, 14))
        self.assertEqual(order.commitment_date, datetime(2026, 12, 10, 15, 0))

    def test_shipped_order_uses_actual_delivery_date(self):
        order = self._create_order(commitment_date=datetime(2026, 12, 10, 15, 0))
        self._ship(self._delivery(order))
        done = order.picking_ids.filtered(lambda picking: picking.state == "done")
        self.assertEqual(order.delivery_status, "full")
        self.assertEqual(order.shipping_date, order._to_shipping_day(done.date_done))

    def test_backorder_drives_the_date(self):
        order = self._create_order(commitment_date=datetime(2026, 12, 10, 15, 0))
        self._ship(self._delivery(order), qty=4.0)
        backorder = self._delivery(order)
        self.assertEqual(len(backorder), 1)
        backorder.scheduled_date = datetime(2026, 12, 21, 15, 0)
        self.assertEqual(order.delivery_status, "partial")
        self.assertEqual(order.shipping_date, date(2026, 12, 21))
        self.assertEqual(order.open_delivery_count, 1)

    def test_cancelled_delivery_falls_back_to_commitment_date(self):
        order = self._create_order(commitment_date=datetime(2026, 12, 10, 15, 0))
        self._delivery(order).scheduled_date = datetime(2026, 12, 14, 15, 0)
        order.picking_ids.action_cancel()
        self.assertEqual(order.shipping_date, date(2026, 12, 10))

    # ------------------------------------------------------------------
    # Inverse (drag and drop)
    # ------------------------------------------------------------------

    def test_moving_reschedules_commitment_and_open_delivery(self):
        order = self._create_order(commitment_date=datetime(2026, 12, 10, 15, 0))
        picking = self._delivery(order)
        picking.scheduled_date = datetime(2026, 12, 11, 18, 30)

        order.shipping_date = date(2026, 12, 17)

        self.assertEqual(order.shipping_date, date(2026, 12, 17))
        # Local time of day is kept on both records.
        self.assertEqual(order.commitment_date, datetime(2026, 12, 17, 15, 0))
        self.assertEqual(picking.scheduled_date, datetime(2026, 12, 17, 18, 30))
        order.invalidate_recordset(["shipping_date"])
        self.assertEqual(order.shipping_date, date(2026, 12, 17))

    def test_moving_quotation_without_time_uses_noon(self):
        order = self._create_order(confirm=False)
        order.shipping_date = date(2026, 12, 17)
        # Noon in Toronto is 17:00 UTC.
        self.assertEqual(order.commitment_date, datetime(2026, 12, 17, 17, 0))

    def test_moving_shipped_order_is_refused(self):
        order = self._create_order(commitment_date=datetime(2026, 12, 10, 15, 0))
        self._ship(self._delivery(order))
        with self.assertRaises(UserError):
            order.shipping_date = date(2026, 12, 17)

    def test_moving_cancelled_order_is_refused(self):
        order = self._create_order(
            confirm=False, commitment_date=datetime(2026, 12, 10, 15, 0)
        )
        order.action_cancel()
        with self.assertRaises(UserError):
            order.shipping_date = date(2026, 12, 17)

    # ------------------------------------------------------------------
    # Late, color, card values
    # ------------------------------------------------------------------

    def _order_on(self, day):
        noon_toronto = datetime.combine(day, datetime.min.time()) + timedelta(hours=17)
        return self._create_order(commitment_date=noon_toronto)

    def test_late_search_and_compute(self):
        today = fields.Date.context_today(self.env["sale.order"])
        late = self._order_on(today - timedelta(days=2))
        due_today = self._order_on(today)
        shipped = self._order_on(today - timedelta(days=2))
        self._ship(self._delivery(shipped))
        orders = late | due_today | shipped

        self.assertEqual(orders.filtered("shipping_is_late"), late)
        domain = [("id", "in", orders.ids)]
        SaleOrder = self.env["sale.order"]
        self.assertEqual(
            SaleOrder.search(domain + [("shipping_is_late", "=", True)]), late
        )
        self.assertEqual(
            SaleOrder.search(domain + [("shipping_is_late", "!=", True)]),
            due_today | shipped,
        )
        self.assertEqual(late.shipping_color, 1)
        self.assertEqual(due_today.shipping_color, 4)

    def test_card_values(self):
        order = self._create_order(commitment_date=datetime(2026, 12, 10, 15, 0))
        self.assertEqual(order.open_delivery_count, 1)
        action = order.action_view_open_deliveries()
        self.assertEqual(action["res_id"], self._delivery(order).id)

    # ------------------------------------------------------------------
    # Access rights
    # ------------------------------------------------------------------

    def test_salesman_sees_and_moves_only_own_orders(self):
        salesman = new_test_user(
            self.env, login="ship_cal_salesman", groups="sales_team.group_sale_salesman"
        )
        own = self._create_order(
            commitment_date=datetime(2026, 12, 10, 15, 0), user_id=salesman.id
        )
        other = self._create_order(commitment_date=datetime(2026, 12, 10, 15, 0))
        other.user_id = self.env.ref("base.user_admin")

        SaleOrder = self.env["sale.order"].with_user(salesman)
        fields_to_read = [
            "shipping_date",
            "shipping_is_late",
            "shipping_color",
            "open_delivery_count",
        ]
        rows = SaleOrder.search_read([("id", "in", (own | other).ids)], fields_to_read)
        self.assertEqual([row["id"] for row in rows], own.ids)

        own.with_user(salesman).write({"shipping_date": "2026-12-18"})
        self.assertEqual(self._delivery(own).scheduled_date.date(), date(2026, 12, 18))


@tagged("post_install", "-at_install")
class TestShippingCalendarUi(HttpCase):
    def test_views_load(self):
        action = self.env.ref(
            "impress_sales_customizations.sale_order_action_shipping_calendar"
        )
        views = self.env["sale.order"].get_views(
            [(view.view_id.id, view.view_mode) for view in action.view_ids]
            + [(action.search_view_id.id, "search")]
        )
        self.assertIn("calendar", views["views"])
        self.assertIn("search", views["views"])

    def test_shipping_calendar_tour(self):
        self.env.company.partner_id.tz = TZ
        partner = self.env["res.partner"].create({"name": "Tour customer"})
        product = self.env["product.product"].create(
            {"name": "Tour product", "type": "consu"}
        )
        order = self.env["sale.order"].create(
            {
                "partner_id": partner.id,
                "client_order_ref": "PO-TOUR-42",
                # Wednesday of the current week: visible in the default week
                # view even on weekends, when weekends are hidden.
                "commitment_date": datetime.combine(
                    date.today() - timedelta(days=date.today().weekday() - 2),
                    datetime.min.time(),
                )
                + timedelta(hours=17),
                "order_line": [
                    Command.create({"product_id": product.id, "product_uom_qty": 4})
                ],
            }
        )
        order.action_confirm()
        self.start_tour(
            "/odoo/action-impress_sales_customizations."
            "sale_order_action_shipping_calendar",
            "impress_sales_customizations_shipping_calendar",
            login="admin",
        )

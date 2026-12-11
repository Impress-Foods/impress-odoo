from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

from odoo.addons.stock.models.stock_picking import StockPicking

DEFAULT_SHIPPING_TIME = time(12, 0)

SHIPPING_COLOR_LATE = 1  # red
SHIPPING_COLOR_STARTED = 2  # orange
SHIPPING_COLOR_PENDING = 4  # cyan
SHIPPING_COLOR_DONE = 10  # green
SHIPPING_COLOR_QUOTATION = 0  # neutral

OPEN_DELIVERY_STATUSES = ("pending", "started", "partial")


class SaleOrder(models.Model):
    _inherit = "sale.order"

    delivery_zip = fields.Char(related="partner_shipping_id.zip", store=True)

    port_of_entry = fields.Char()
    freight_carrier = fields.Char()

    duty_included_in_value = fields.Boolean(string="Duty Included in Invoice Value")
    brokerage_included_in_value = fields.Boolean(
        string="Brokerage Included in Invoice Value"
    )
    adcvd_included_in_value = fields.Boolean(string="AD/CVD Included in Invoice Value")
    freight_included_in_value = fields.Boolean(
        string="Freight Included in Invoice Value"
    )
    estimated_freight_charges = fields.Float()

    delivered_gross_weight = fields.Float(compute="_compute_delivered_gross_weight")
    ordered_gross_weight = fields.Float(compute="_compute_ordered_gross_weight")

    delivered_net_weight = fields.Float(compute="_compute_delivered_net_weight")
    ordered_net_weight = fields.Float(compute="_compute_ordered_net_weight")

    shipping_date = fields.Date(
        compute="_compute_shipping_date",
        inverse="_inverse_shipping_date",
        store=True,
        readonly=False,
        index=True,
        copy=False,
        help="Day the order ships. Follows the earliest open delivery when there "
        "is one (the warehouse may have rescheduled it), then the actual "
        "delivery date once shipped, then the commitment date.",
    )
    shipping_is_late = fields.Boolean(
        string="Late Shipment",
        compute="_compute_shipping_is_late",
        search="_search_shipping_is_late",
        help="The shipping date is past and the order is not fully delivered.",
    )

    shipping_color = fields.Integer(compute="_compute_shipping_color")
    open_delivery_count = fields.Integer(compute="_compute_open_delivery_count")

    @api.depends("order_line", "order_line.ordered_gross_weight")
    def _compute_ordered_gross_weight(self):
        for rec in self:
            rec.ordered_gross_weight = sum(
                rec.mapped("order_line.ordered_gross_weight")
            )

    @api.depends("order_line", "order_line.delivered_gross_weight")
    def _compute_delivered_gross_weight(self):
        for rec in self:
            rec.delivered_gross_weight = sum(
                rec.mapped("order_line.delivered_gross_weight")
            )

    @api.depends("order_line", "order_line.ordered_net_weight")
    def _compute_ordered_net_weight(self):
        for rec in self:
            rec.ordered_net_weight = sum(rec.mapped("order_line.ordered_net_weight"))

    @api.depends("order_line", "order_line.delivered_net_weight")
    def _compute_delivered_net_weight(self):
        for rec in self:
            rec.delivered_net_weight = sum(
                rec.mapped("order_line.delivered_net_weight")
            )

    @api.depends(
        "commitment_date",
        "picking_ids.scheduled_date",
        "picking_ids.date_done",
        "picking_ids.state",
        "picking_ids.picking_type_id",
        "warehouse_id.partner_id.tz",
        "company_id.partner_id.tz",
    )
    def _compute_shipping_date(self):
        for order in self:
            moment = order._get_shipping_datetime()
            order.shipping_date = order._to_shipping_day(moment) if moment else False

    def _inverse_shipping_date(self):
        """Move the order to another day (calendar drag and drop).

        The commitment date is the reference, but the open deliveries are what
        ``shipping_date`` follows, so they are rescheduled to the same day too;
        otherwise the order would jump back to the delivery's date.
        """
        for order in self:
            if not order.shipping_date:
                continue
            open_pickings = order._get_open_outgoing_pickings()
            if not open_pickings and order._get_outgoing_pickings().filtered(
                lambda picking: picking.state == "done"
            ):
                raise UserError(
                    self.env._(
                        "%(order)s has already shipped: "
                        "its shipping date cannot change.",
                        order=order.name,
                    )
                )
            if order.state == "cancel":
                raise UserError(
                    self.env._(
                        "%(order)s is cancelled: its shipping date cannot change.",
                        order=order.name,
                    )
                )

            day = order.shipping_date
            order.commitment_date = order._move_to_shipping_day(
                day, order.commitment_date
            )
            for picking in open_pickings:
                picking.scheduled_date = order._move_to_shipping_day(
                    day, picking.scheduled_date
                )

    @api.depends("shipping_date", "delivery_status")
    @api.depends_context("tz")
    def _compute_shipping_is_late(self):
        today = fields.Date.context_today(self)
        for order in self:
            order.shipping_is_late = bool(
                order.shipping_date
                and order.shipping_date < today
                and order.delivery_status in OPEN_DELIVERY_STATUSES
            )

    def _search_shipping_is_late(self, operator, value):
        if operator not in ("=", "!=") or not isinstance(value, bool):
            return NotImplemented
        late_domain = Domain(
            [
                ("shipping_date", "<", fields.Date.context_today(self)),
                ("delivery_status", "in", OPEN_DELIVERY_STATUSES),
            ]
        )
        is_late = (operator == "=") == value
        return late_domain if is_late else ~late_domain

    @api.depends("shipping_is_late", "delivery_status", "state")
    def _compute_shipping_color(self):
        for order in self:
            if order.state != "sale":
                order.shipping_color = SHIPPING_COLOR_QUOTATION
            elif order.shipping_is_late:
                order.shipping_color = SHIPPING_COLOR_LATE
            elif order.delivery_status == "full":
                order.shipping_color = SHIPPING_COLOR_DONE
            elif order.delivery_status in ("started", "partial"):
                order.shipping_color = SHIPPING_COLOR_STARTED
            else:
                order.shipping_color = SHIPPING_COLOR_PENDING

    @api.depends("picking_ids.state", "picking_ids.picking_type_id")
    def _compute_open_delivery_count(self):
        for order in self:
            order.open_delivery_count = len(order._get_open_outgoing_pickings())

    def _get_outgoing_pickings(self) -> StockPicking:
        return self.picking_ids.filtered(
            lambda picking: picking.picking_type_code == "outgoing"
        )

    def _get_open_outgoing_pickings(self) -> StockPicking:
        return self._get_outgoing_pickings().filtered(
            lambda picking: picking.state not in ("done", "cancel")
        )

    def _get_shipping_tz(self) -> ZoneInfo:
        """Timezone in which a shipping datetime is turned into a day.

        The stored value must not depend on who triggered the recompute, so the
        warehouse address, then the company address, win over the user.
        """
        self.ensure_one()
        tz_name = (
            self.warehouse_id.partner_id.tz
            or self.company_id.partner_id.tz
            or self.env.user.tz
            or "UTC"
        )
        return ZoneInfo(tz_name)

    def _get_shipping_datetime(self) -> datetime | None:
        """UTC datetime the order ships, or None when it cannot be known."""
        self.ensure_one()
        open_pickings = self._get_open_outgoing_pickings()
        if open_pickings:
            return min(open_pickings.mapped("scheduled_date"))
        done_dates = [
            picking.date_done
            for picking in self._get_outgoing_pickings()
            if picking.state == "done" and picking.date_done
        ]
        if done_dates:
            return max(done_dates)
        return self.commitment_date or None

    def _to_shipping_day(self, moment: datetime) -> date:
        utc_moment = moment.replace(tzinfo=ZoneInfo("UTC"))
        return utc_moment.astimezone(self._get_shipping_tz()).date()

    def _move_to_shipping_day(self, day: date, reference: datetime | None) -> datetime:
        """Naive UTC datetime on ``day`` keeping the local time of ``reference``."""
        tz = self._get_shipping_tz()
        local_time = DEFAULT_SHIPPING_TIME
        if reference:
            local_time = reference.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz).time()
        local_moment = datetime.combine(day, local_time, tzinfo=tz)
        return local_moment.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)

    def action_view_open_deliveries(self):
        """Open the deliveries still to ship (calendar popover button)."""
        self.ensure_one()
        open_pickings = self._get_open_outgoing_pickings()
        if not open_pickings:
            # _get_action_view_picking indexes the recordset: never pass it empty.
            return self.action_view_delivery()
        return self._get_action_view_picking(open_pickings)

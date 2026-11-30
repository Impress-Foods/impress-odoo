import json
from datetime import datetime, time

from odoo import api, fields, models
from odoo.fields import Domain


class MrpCampaignCreator(models.Model):
    _name = "mrp.campaign.wizard.creator"
    _description = "Wizard for campaign creation"

    product_id = fields.Many2one(
        comodel_name="product.product",
        domain="[('product_tmpl_id.is_campaign_anchor', '=', True)]",
    )
    planned_date = fields.Date(default=lambda self: fields.Date.today())
    date_from = fields.Date(
        string="Sources From",
        default=lambda self: fields.Date.subtract(fields.Date.today(), days=90),
        help="Hide the sources dated before this day. Clear it to show all of them.",
    )
    campaign_id = fields.Many2one("mrp.campaign")

    workflow_type = fields.Selection([("direct", "Direct")])

    available_lines = fields.Char(
        help="JSON array of demand lines. Fields: id, name, qty, date, additional_ref",
    )
    selected_line_ids = fields.Char(
        help="JSON array of selected line IDs",
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)

        if res.get("campaign_id"):
            campaign = self.env["mrp.campaign"].browse(res["campaign_id"])
            res["product_id"] = campaign.product_id.id
            res["workflow_type"] = campaign.workflow_type

        # Compute available_lines if product_id and workflow_type are set
        if res.get("product_id") and res.get("workflow_type"):
            temp_wizard = self.new(
                {
                    "product_id": res["product_id"],
                    "workflow_type": res["workflow_type"],
                    "date_from": res.get("date_from"),
                }
            )
            available_lines = temp_wizard._get_available_lines()
            res["available_lines"] = json.dumps(available_lines)

        return res

    @api.onchange("product_id")
    def _onchange_product_id(self):
        self.ensure_one()
        self.available_lines = json.dumps(self._get_available_lines())
        self.selected_line_ids = "[]"

    @api.onchange("date_from")
    def _onchange_date_from(self) -> None:
        """Unlike a product change, the selection stays valid: keep it."""
        self.ensure_one()
        self.available_lines = json.dumps(self._get_available_lines())

    # -------------------------------------------------------------------------
    # SOURCES (hooks for workflow bridges)
    # -------------------------------------------------------------------------
    def _get_source_model(self) -> str:
        return "stock.move"

    def _get_source_domain(self) -> Domain:
        """Domain of the sources of the workflow, for display and confirmation."""
        self.ensure_one()
        if self.workflow_type != "direct":
            return Domain.FALSE
        return (
            Domain("product_id.anchor_product_id", "=", self.product_id.id)
            & Domain("state", "not in", ["draft", "done", "cancel"])
            # Goods coming back from a customer are not demand. Return links are
            # not always set, and Pick moves are internal: test the source only.
            & Domain("location_id.usage", "!=", "customer")
            & (
                Domain("sale_line_id", "!=", False)
                | Domain("picking_id.picking_type_code", "=", "outgoing")
            )
        )

    def _get_source_date_domain(self, start: datetime) -> Domain:
        """Domain of the sources dated from start on. Only used for display."""
        return Domain("date_deadline", ">=", start) | (
            Domain("date_deadline", "=", False) & Domain("date", ">=", start)
        )

    def _get_display_domain(self) -> Domain:
        """Selected sources stay displayed, whatever their date."""
        self.ensure_one()
        if not self.date_from:
            return Domain.TRUE
        start = datetime.combine(self.date_from, time.min)
        return self._get_source_date_domain(start) | Domain(
            "id", "in", self._get_selected_ids()
        )

    def _filter_sources(self, sources: models.Model) -> models.Model:
        """Hook for conditions that cannot be expressed in a domain."""
        return sources

    def _get_remaining_qty_by_source(self, sources: models.Model) -> dict[int, float]:
        return self.env["stock.move"]._get_qty_to_fulfill_by_moves(sources)

    def _prepare_available_lines(
        self, sources: models.Model, qty_by_source: dict[int, float]
    ) -> list[dict]:
        return [
            {
                "id": move.id,
                "name": f"{move.origin or 'No origin'} "
                f"| {move.product_id.display_name}",
                "qty": qty_by_source[move.id],
                "uom": move.product_uom.display_name,
                "date": move.date_deadline.isoformat() if move.date_deadline else None,
                "additional_ref": move.sale_customer_ref or "",
            }
            for move in sources
        ]

    def _get_valid_sources(self, extra_domain: Domain = Domain.TRUE) -> models.Model:
        """Sources of the workflow that still have a quantity to plan."""
        self.ensure_one()
        source_model = self.env[self._get_source_model()]
        if not self.product_id:
            return source_model
        sources = self._filter_sources(
            source_model.search(self._get_source_domain() & extra_domain)
        )
        qty_by_source = self._get_remaining_qty_by_source(sources)
        return sources.filtered(lambda source: qty_by_source[source.id] > 0)

    def _get_available_lines(self) -> list[dict]:
        self.ensure_one()
        sources = self._get_valid_sources(self._get_display_domain())
        qty_by_source = self._get_remaining_qty_by_source(sources)
        return self._prepare_available_lines(sources, qty_by_source)

    def _get_selected_ids(self) -> list[int]:
        return json.loads(self.selected_line_ids or "[]")

    def _get_selected_sources(self) -> models.Model:
        return self._get_valid_sources(Domain("id", "in", self._get_selected_ids()))

    def _create_demands(self, campaign) -> None:
        if self.workflow_type == "direct":
            self._create_demands_direct(campaign)

    def _create_demands_direct(self, campaign) -> None:
        selected_moves = self._get_selected_sources()
        if not selected_moves:
            return

        qty_by_move = self.env["stock.move"]._get_qty_to_fulfill_by_moves(
            selected_moves
        )

        grouped = {}
        for move in selected_moves:
            product = move.product_id
            if product not in grouped:
                grouped[product] = []
            grouped[product].append(move)

        target_values = []
        for product, moves in grouped.items():
            bom = (
                self.env["mrp.bom"]
                ._bom_find(products=product, company_id=campaign.company_id.id)
                .get(product)
            )

            demand_line = campaign.demand_line_ids.filtered(
                lambda d, p=product: d.product_id == p
            )

            if not demand_line:
                demand_line = self.env["mrp.campaign.demand"].create(
                    {
                        "campaign_id": campaign.id,
                        "product_id": product.id,
                        "bom_id": bom.id if bom else False,
                    }
                )

            for move in moves:
                target_values.append(
                    {
                        "demand_id": demand_line.id,
                        "workflow_type": "direct",
                        "target_id": move.id,
                        "promised_qty": qty_by_move[move.id],
                    }
                )

        self.env["mrp.campaign.demand.target"].create(target_values)

    def process_wizard(self) -> dict | None:
        campaign = self.campaign_id
        result = None
        if not campaign:
            campaign = self.env["mrp.campaign"].create(
                {
                    "product_id": self.product_id.id,
                    "workflow_type": self.workflow_type,
                    "date_planned_start": self.planned_date,
                }
            )
            result = {
                "type": "ir.actions.act_window",
                "res_model": "mrp.campaign",
                "views": [[False, "form"]],
                "res_id": campaign.id,
                "target": "current",
            }

        self._create_demands(campaign)

        return result

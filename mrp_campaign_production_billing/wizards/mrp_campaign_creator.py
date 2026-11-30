from odoo import fields, models

from odoo.addons.mrp_campaign.models.mrp_campaign import MrpCampaign
from odoo.addons.mrp_campaign.models.mrp_campaign_demand import MrpCampaignDemand
from odoo.addons.product.models.product_product import ProductProduct
from odoo.addons.sale.models.sale_order_line import SaleOrderLine


class MrpCampaignCreator(models.Model):
    _inherit = "mrp.campaign.wizard.creator"

    workflow_type = fields.Selection(
        selection_add=[("production_billing", "Production Billing")]
    )

    def _get_available_lines(self) -> list[dict]:
        self.ensure_one()
        if self.workflow_type != "production_billing":
            return super()._get_available_lines()

        if not self.product_id:
            return []

        result = []
        seen_sol_ids: set[int] = set()
        end_products = self.env["product.product"].search(
            [("anchor_product_id", "=", self.product_id.id)]
        )

        for end_product in end_products:
            bom = self.env["mrp.bom"]._bom_find(end_product).get(end_product)
            if not bom or not bom.billing_product_id:
                continue
            billing_product = bom.billing_product_id
            sols = self.env["sale.order.line"].search(
                [
                    ("product_id", "=", billing_product.id),
                    ("order_id.state", "=", "sale"),
                    ("order_id.invoice_status", "!=", "invoiced"),
                ]
            )
            for sol in self._filter_unfinished_lines(sols):
                if sol.id in seen_sol_ids:
                    continue
                seen_sol_ids.add(sol.id)

                allocated = sum(
                    self.env["mrp.campaign.demand.target"]
                    .sudo()
                    .search(
                        [
                            ("workflow_type", "=", "production_billing"),
                            ("target_id", "=", sol.id),
                        ]
                    )
                    .mapped("promised_qty")
                )
                remaining = sol.product_uom_qty - allocated
                if remaining <= 0:
                    continue

                result.append(
                    {
                        "id": sol.id,
                        "name": f"{sol.order_id.name} | "
                        f"{sol.order_id.client_order_ref or ''}",
                        "qty": remaining,
                        "uom": sol.product_uom_id.display_name,
                        "date": sol.order_id.date_order.isoformat()
                        if sol.order_id.date_order
                        else None,
                        "additional_ref": end_product.display_name,
                    }
                )

        return result

    def _get_valid_sources(self):
        if self.workflow_type != "production_billing":
            return super()._get_valid_sources()

        if not self.product_id:
            return self.env["sale.order.line"]

        end_products = self.env["product.product"].search(
            [("anchor_product_id", "=", self.product_id.id)]
        )
        billing_products = self.env["product.product"]
        for ep in end_products:
            bom = self.env["mrp.bom"]._bom_find(ep).get(ep)
            if bom and bom.billing_product_id:
                billing_products |= bom.billing_product_id
        sols = self.env["sale.order.line"].search(
            [
                ("product_id", "in", billing_products.ids),
                ("order_id.state", "=", "sale"),
                ("order_id.invoice_status", "!=", "invoiced"),
            ]
        )
        return self._filter_unfinished_lines(sols)

    def _filter_unfinished_lines(self, sols: SaleOrderLine) -> SaleOrderLine:
        """Drop lines already delivered or invoiced in full.

        Order-level invoice_status is not enough: one pending line keeps every
        other line of the order open.
        """
        return sols.filtered(
            lambda sol: sol.product_uom_id.compare(
                max(sol.qty_delivered, sol.qty_invoiced), sol.product_uom_qty
            )
            < 0
        )

    def _create_demands(self, campaign) -> None:
        if self.workflow_type != "production_billing":
            return super()._create_demands(campaign)
        return self._create_demands_production_billing(campaign)

    def _create_demands_production_billing(self, campaign) -> None:
        selected = self._get_selected_sources()
        if not selected:
            return

        target_values = []
        for sol in selected:
            end_product = self._get_end_product_for_sol(sol)
            promised_qty = sol.product_uom_qty - self._compute_allocated_qty(sol)
            if not end_product or promised_qty <= 0:
                continue
            demand = self._get_or_create_billing_demand(campaign, end_product, sol)
            target_values.append(
                {
                    "demand_id": demand.id,
                    "target_id": sol.id,
                    "promised_qty": promised_qty,
                }
            )
        self.env["mrp.campaign.demand.target"].create(target_values)

    def _get_or_create_billing_demand(
        self,
        campaign: MrpCampaign,
        end_product: ProductProduct,
        sol: SaleOrderLine,
    ) -> MrpCampaignDemand:
        """Return the campaign's demand for this line. A demand bills a single line."""
        demand = campaign.demand_line_ids.filtered(
            lambda d: d.product_id == end_product and d.sale_order_line_id == sol
        )[:1]
        if demand:
            return demand
        bom = self.env["mrp.bom"]._bom_find(end_product).get(end_product)
        return self.env["mrp.campaign.demand"].create(
            {
                "campaign_id": campaign.id,
                "product_id": end_product.id,
                "bom_id": bom.id if bom else False,
            }
        )

    def _compute_allocated_qty(self, sol):
        """Compute already allocated qty for SOL in production_billing workflow."""
        return sum(
            self.env["mrp.campaign.demand.target"]
            .sudo()
            .search(
                [
                    ("workflow_type", "=", "production_billing"),
                    ("target_id", "=", sol.id),
                ]
            )
            .mapped("promised_qty")
        )

    def _get_end_product_for_sol(self, sol):
        if not self.product_id:
            return False

        end_products = self.env["product.product"].search(
            [("anchor_product_id", "=", self.product_id.id)]
        )
        for ep in end_products:
            bom = self.env["mrp.bom"]._bom_find(ep).get(ep)
            if bom and bom.billing_product_id.id == sol.product_id.id:
                return ep
        return False

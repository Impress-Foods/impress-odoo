from datetime import datetime

from odoo import fields, models
from odoo.fields import Domain

from odoo.addons.mrp_campaign.models.mrp_campaign import MrpCampaign
from odoo.addons.mrp_campaign.models.mrp_campaign_demand import MrpCampaignDemand
from odoo.addons.product.models.product_product import ProductProduct
from odoo.addons.sale.models.sale_order_line import SaleOrderLine


class MrpCampaignCreator(models.Model):
    _inherit = "mrp.campaign.wizard.creator"

    workflow_type = fields.Selection(
        selection_add=[("production_billing", "Production Billing")]
    )

    def _get_source_model(self) -> str:
        if self.workflow_type != "production_billing":
            return super()._get_source_model()
        return "sale.order.line"

    def _get_source_domain(self) -> Domain:
        if self.workflow_type != "production_billing":
            return super()._get_source_domain()
        billing_product_ids = [
            product.id for product in self._get_end_product_by_billing_product()
        ]
        return (
            Domain("product_id", "in", billing_product_ids)
            & Domain("order_id.state", "=", "sale")
            & Domain("order_id.invoice_status", "!=", "invoiced")
        )

    def _get_source_date_domain(self, start: datetime) -> Domain:
        if self.workflow_type != "production_billing":
            return super()._get_source_date_domain(start)
        return Domain("order_id.date_order", ">=", start)

    def _filter_sources(self, sources: models.Model) -> models.Model:
        """Drop lines already delivered or invoiced in full.

        Order-level invoice_status is not enough: one pending line keeps every
        other line of the order open.
        """
        if self.workflow_type != "production_billing":
            return super()._filter_sources(sources)
        return sources.filtered(
            lambda sol: sol.product_uom_id.compare(
                max(sol.qty_delivered, sol.qty_invoiced), sol.product_uom_qty
            )
            < 0
        )

    def _get_remaining_qty_by_source(self, sources: models.Model) -> dict[int, float]:
        if self.workflow_type != "production_billing":
            return super()._get_remaining_qty_by_source(sources)
        allocated = self.env["mrp.campaign.demand.target"]._get_promised_qty_by_source(
            sources
        )
        return {
            sol.id: sol.product_uom_qty - allocated.get(sol.id, 0.0) for sol in sources
        }

    def _prepare_available_lines(
        self, sources: models.Model, qty_by_source: dict[int, float]
    ) -> list[dict]:
        if self.workflow_type != "production_billing":
            return super()._prepare_available_lines(sources, qty_by_source)
        end_products = self._get_end_product_by_billing_product()
        return [
            {
                "id": sol.id,
                "name": f"{sol.order_id.name} | {sol.order_id.client_order_ref or ''}",
                "qty": qty_by_source[sol.id],
                "uom": sol.product_uom_id.display_name,
                "date": sol.order_id.date_order.isoformat()
                if sol.order_id.date_order
                else None,
                "additional_ref": end_products[sol.product_id].display_name,
            }
            for sol in sources
        ]

    def _get_end_product_by_billing_product(
        self,
    ) -> dict[ProductProduct, ProductProduct]:
        """Map each billing product to the first end product billed through it."""
        self.ensure_one()
        end_products = self.env["product.product"].search(
            Domain("anchor_product_id", "=", self.product_id.id)
        )
        bom_by_product = self.env["mrp.bom"]._bom_find(end_products)
        result = {}
        for end_product in end_products:
            billing_product = bom_by_product[end_product].billing_product_id
            if billing_product:
                result.setdefault(billing_product, end_product)
        return result

    def _create_demands(self, campaign) -> None:
        if self.workflow_type != "production_billing":
            return super()._create_demands(campaign)
        return self._create_demands_production_billing(campaign)

    def _create_demands_production_billing(self, campaign) -> None:
        selected = self._get_selected_sources()
        if not selected:
            return

        qty_by_source = self._get_remaining_qty_by_source(selected)
        end_products = self._get_end_product_by_billing_product()
        target_values = []
        for sol in selected:
            end_product = end_products[sol.product_id]
            demand = self._get_or_create_billing_demand(campaign, end_product, sol)
            target_values.append(
                {
                    "demand_id": demand.id,
                    "target_id": sol.id,
                    "promised_qty": qty_by_source[sol.id],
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

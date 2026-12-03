import logging
from typing import Any

from odoo import fields, models
from odoo.exceptions import ValidationError

from odoo.addons.sale.models.sale_order import SaleOrder
from odoo.addons.stock.models.stock_picking import StockPicking

from .clickship_request import ClickshipProvider
from .schema import RateResponse

_logger = logging.getLogger(__name__)


class ClickShipCarrier(models.Model):
    _inherit = "delivery.carrier"

    delivery_type = fields.Selection(
        selection_add=[("clickship", "Click Ship")],
        ondelete={
            "clickship": lambda recs: recs.write(
                {"delivery_type": "fixed", "fixed_price": 0}
            )
        },
    )

    clickship_api_key = fields.Char(string="Click Ship Key")
    clickship_payment_methods = fields.One2many(
        "clickship.payment_method",
        "delivery_carrier_id",
    )
    clickship_payment_method = fields.Many2one(
        "clickship.payment_method", domain="[('delivery_carrier_id', '=', id)]"
    )

    def clickship_rate_shipment(
        self, order: StockPicking | SaleOrder
    ) -> dict[str, bool | float]:
        sr = ClickshipProvider(
            self.log_xml,
            self.env,
            prod_environment=self.prod_environment,
            token=self.clickship_api_key,
        )
        contact = self._get_shipper_contact(order.company_id)
        res = sr.get_rate(order, contact)
        price = int(res.total.value) / 100.0

        return {
            "success": True,
            "price": price,
            "error_message": False,
            "warning_message": False,
        }

    def clickship_get_raw_rates(self, order: StockPicking | SaleOrder) -> RateResponse:
        contact = self._get_shipper_contact(order.company_id)
        sr = ClickshipProvider(
            self.log_xml,
            self.env,
            prod_environment=self.prod_environment,
            token=self.clickship_api_key,
        )

        res = sr.get_raw_rates(order, contact)
        return res

    def clickship_send_shipping(self, pickings: StockPicking) -> list[dict[str, Any]]:
        sr = ClickshipProvider(
            self.log_xml,
            self.env,
            prod_environment=self.prod_environment,
            token=self.clickship_api_key,
        )
        res: list[dict[str, Any]] = []
        for picking in pickings:
            contact = self._get_shipper_contact(picking.company_id)
            booking = sr.book_shipment(picking, contact)
            res.append(booking)
            picking.clickship_tracking_url = booking["tracking_url"]
            picking.clickship_shipment_id = booking["shipment_id"]

            picking.delete_labels()

            if booking.get("label_error"):
                picking.message_post(
                    body=self.env._(
                        "Could not retrieve the shipping labels: %s",
                        booking["label_error"],
                    )
                )

            label_data = booking.get("label_data") or {}
            pdf_att_id = self._clickship_create_label_attachment(
                picking,
                label_data.get("pdf"),
                label="PDF",
                extension=".pdf",
                mimetype="application/pdf",
            )
            zpl_att_id = self._clickship_create_label_attachment(
                picking,
                label_data.get("zpl"),
                label="ZPL",
                extension=".zpl",
                mimetype="text/plain",
            )

            picking.shipping_label_pdf_id = pdf_att_id
            picking.shipping_label_zpl_id = zpl_att_id
            if zpl_att_id:
                picking.shipping_label_attachment_id = zpl_att_id.id
        return res

    def _clickship_create_label_attachment(
        self,
        picking: StockPicking,
        data: str | None,
        *,
        label: str,
        extension: str,
        mimetype: str,
    ) -> Any:
        if not data:
            return self.env["ir.attachment"]
        return self.env["ir.attachment"].create(
            {
                "name": f"{picking.name} {label} Shipping Labels{extension}",
                "type": "binary",
                "datas": data,
                "res_model": "stock.picking",
                "res_id": picking.id,
                "mimetype": mimetype,
            }
        )

    def clickship_get_tracking_link(self, picking: StockPicking) -> str:
        return picking.clickship_tracking_url

    def clickship_cancel_shipment(self, picking: StockPicking) -> None:
        sr = ClickshipProvider(
            self.log_xml,
            self.env,
            prod_environment=self.prod_environment,
            token=self.clickship_api_key,
        )
        res = sr.cancel_shipment(picking.clickship_shipment_id)

        if res:
            picking.clickship_shipment_id = None
            picking.clickship_tracking_url = None
            picking.delete_labels()
        else:
            raise ValidationError(self.env._("Failed to cancel shipment!"))

    def _clickship_get_default_custom_package_code(self) -> str:
        return ""

    def button_get_payment_methods(self) -> None:
        """Fetch payment methods from Clickship and update the model."""
        if not self.clickship_api_key:
            raise ValidationError(self.env._("Clickship API key is not set."))

        self.env["clickship.payment_method"].search(
            [("delivery_carrier_id", "=", self.id)]
        ).unlink()

        sr = ClickshipProvider(
            self.log_xml,
            self.env,
            prod_environment=self.prod_environment,
            token=self.clickship_api_key,
        )
        payment_methods = sr._get_payment_methods()

        if isinstance(payment_methods, dict):
            return

        method_vals = [
            {
                "name": method["label"],
                "code": method["id"],
                "delivery_carrier_id": self.id,
            }
            for method in payment_methods
        ]
        self.env["clickship.payment_method"].create(method_vals)

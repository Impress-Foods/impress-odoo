from odoo import models

from odoo.addons.base.models.res_partner import ResPartner
from odoo.addons.stock.models.stock_picking import StockPicking

# Longest reference value UPS accepts
UPS_REFERENCE_MAX_LENGTH = 35


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    def _prepare_shipping_data(self, picking: StockPicking) -> tuple:
        """Extends delivery_ups_rest: delivery.carrier._prepare_shipping_data.

        The shipping reference of the delivery becomes the shipment's first
        reference. Without one, UPS gets the picking name, as before. UPS leaves
        shipment references out of US and Puerto Rico domestic shipments.
        """
        packages, shipment_info, *rest = super()._prepare_shipping_data(picking)
        if picking.shipping_reference:
            references = shipment_info.get("reference_number") or []
            shipment_info["reference_number"] = [
                self._ups_shipping_reference(picking),
                *references[1:],
            ]
        return packages, shipment_info, *rest

    def _ups_shipping_reference(self, picking: StockPicking) -> dict:
        """The UPS reference entry holding the shipping reference of ``picking``."""
        return {
            "Code": "PO",  # Purchase Order Number, in UPS reference codes
            "Value": picking.shipping_reference[:UPS_REFERENCE_MAX_LENGTH],
        }

    def _ups_shipper_contact(self) -> ResPartner:
        """The contact UPS gets as the shipper instead of the company, if any.

        Read by the wrappers of UPSRequest (see ups_request.py): it only exists
        where this module is installed.
        """
        self.ensure_one()
        return self.shipper_contact_id

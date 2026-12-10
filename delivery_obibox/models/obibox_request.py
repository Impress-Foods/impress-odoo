import base64
import binascii
import io
import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

import requests
from dateutil.relativedelta import relativedelta
from pydantic import BaseModel
from requests.auth import HTTPBasicAuth
from werkzeug.urls import url_join

from odoo.exceptions import UserError, ValidationError
from odoo.orm.environments import Environment

from odoo.addons.base.models.res_company import ResCompany
from odoo.addons.base.models.res_partner import ResPartner
from odoo.addons.delivery.models.delivery_carrier import DeliveryCarrier
from odoo.addons.product.models.uom_uom import UomUom
from odoo.addons.sale.models.sale_order import SaleOrder
from odoo.addons.stock.models.stock_package import StockPackage
from odoo.addons.stock.models.stock_picking import StockPicking

from .schema import (
    Box,
    BoxesDimensions,
    Rate,
    RateRequest,
    ShippingRequestMulti,
    Tracking,
)

_logger = logging.getLogger(__name__)
days = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4}


def make_base64_data(data: str | bytes | io.BytesIO) -> str:
    if isinstance(data, io.BytesIO):
        data = data.getvalue()
    if isinstance(data, str):
        data = data.encode()
    return base64.b64encode(data).decode("utf-8")


def base64_to_bytes(data: str) -> io.BytesIO:
    return io.BytesIO(base64.b64decode(data))


class ObiboxProvider:
    def __init__(
        self,
        debug_logger,
        env: Environment,
        prod_environment: bool = False,
        username: str = "",
        token: str = "",
        *,
        carrier: DeliveryCarrier,
    ):
        self.debug_logger = debug_logger
        self.carrier = carrier
        self.session = requests.Session()
        self.username = username
        self.token = token
        self.env = env

        if not prod_environment:
            self.url = "https://integrationapi.sandbox.agmtsolution.com/api/"
        else:
            self.url = "https://integrationapi.xpedigo.com/api/"

    def check_coverage(self, partner: ResPartner) -> bool:
        zip_code = partner.zip
        if not zip_code:
            raise ValidationError(
                self.env._("Could not find zip code for partner %s", partner.name)
            )

        response = self._make_api_request(f"Order/GetServices/{zip_code}", "GET")

        return not (
            not response or isinstance(response, dict) and response.get("errors", False)
        )

    def get_rate(self, order: SaleOrder | StockPicking) -> dict[str, bool | float]:
        data = self._make_rate_request(order)
        res = self._get_rate(data)

        return {
            "success": True,
            "price": res.price_in_cad,
            "error_message": False,
            "warning_message": False,
        }

    def book_shipment(self, StockPicking: StockPicking) -> dict[str, Any]:
        rate_request = self._make_rate_request(StockPicking)
        rate = self._get_rate(rate_request)
        price = rate.price_in_cad if rate else 0
        data = self._make_shipment_request(StockPicking)

        response = self._make_api_request(
            "Order/PostOrderMulti", method="POST", payload=data
        )

        trackings = [Tracking.model_validate(tracking) for tracking in response]

        res = {
            "exact_price": price,
            "tracking_number": trackings[0].tracking_number,
            "trackings": trackings,
            "label_data": {},
            "label_error": False,
        }

        try:
            res["label_data"] = self._get_label_data(trackings)
        except (UserError, ValidationError) as error:
            _logger.exception(
                "Could not retrieve labels for shipment %s",
                trackings[0].tracking_number,
            )
            res["label_error"] = str(error)

        return res

    def cancel_shipment(self, picking: StockPicking) -> bool:
        trackings = picking.obibox_tracking_numbers.split(",")
        for tracking in trackings:
            res = self._cancel_shipment(tracking)
            if isinstance(res, str):
                raise ValidationError(self._("Could not cancel shipment: %s", res))
        return True

    def _make_api_request(
        self,
        endpoint: str,
        method: str = "GET",
        payload: None | dict | BaseModel | str = None,
        params: None | dict = None,
    ) -> dict[str, Any] | list[dict[str, Any]]:
        if not payload:
            payload = {}

        auth = HTTPBasicAuth(self.username, self.token)
        headers = {"Content-Type": "application/json"}
        access_url = url_join(self.url, endpoint)

        if isinstance(payload, BaseModel):
            payload = payload.model_dump(exclude_none=True, by_alias=True)

        try:
            self.debug_logger(
                f"{access_url} {method} \n {payload}",
                f"obibox_request_{endpoint}",
            )
            match method:
                case "GET":
                    response = self.session.get(
                        access_url,
                        params=params,
                        auth=auth,
                        headers=headers,
                        timeout=30,
                    )
                case "POST":
                    response = self.session.post(
                        access_url,
                        params=params,
                        json=payload,
                        auth=auth,
                        headers=headers,
                        timeout=30,
                    )
                case "DELETE":
                    response = self.session.delete(
                        access_url,
                        params=params,
                        data=payload,
                        auth=auth,
                        headers=headers,
                        timeout=30,
                    )
                case _:
                    self.debug_logger(f"Unsupported method: {method}")
                    return {"errors": {"method": f"Unsupported method: {method}"}}

            response_json = response.json()

            self.debug_logger(
                f"{response.status_code}\n{response.text}",
                f"obibox_response_{endpoint}",
            )
            return response_json

        except requests.exceptions.ConnectionError as error:
            self.debug_logger(
                f"Connection Error: {error} with the given URL: {access_url}",
                "obibox_request",
            )
            return {
                "errors": {
                    "timeout": "Cannot reach the server. Please try again later."
                }
            }
        except json.decoder.JSONDecodeError as error:
            self.debug_logger(f"JSON Decode Issue: {error}", "obibox_request")
            return {"errors": {"JSONDecodeError": str(error)}}

    def _get_rate(self, data: RateRequest) -> Rate:
        endpoint = "Order/GetRatesPerServices"

        response = self._make_api_request(endpoint, method="POST", payload=data)
        try:
            if isinstance(response, list):
                res = Rate.model_validate(response[0])
            else:
                raise KeyError
        except KeyError as e:
            self.debug_logger(f"Rate not found: {e}", "obibox_request")
            raise ValidationError(self.env._("Rate not found: %s", e)) from e
        return res

    def _cancel_shipment(self, tracking: str) -> bool | str:
        res = self._make_api_request(f"Order/{tracking}", "DELETE")
        if isinstance(res, dict) and res.get("errors"):
            return res["errors"]
        return True

    def _get_shipper(self, order: SaleOrder | StockPicking) -> ResPartner:
        """The contact shipping: the carrier's shipper contact, or the company."""
        return self.carrier._get_shipper_contact(order.company_id)

    def _get_postal_code(self, order: SaleOrder | StockPicking) -> str:
        if isinstance(order, SaleOrder):
            return order.partner_shipping_id.zip or ""
        elif isinstance(order, StockPicking):
            return order.partner_id.zip or ""
        else:
            _logger.error("Unsupported order type for postal code extraction.")
            return ""

    def _make_package(self, package: StockPackage) -> tuple[Box, BoxesDimensions]:
        box = Box()
        package_type = package.package_type_id

        feet: UomUom = package.env.ref("uom.product_uom_foot")
        inches: UomUom = package.env.ref("uom.product_uom_inch")
        pounds: UomUom = package.env.ref("uom.product_uom_lb")

        length_uom: UomUom = package.env["uom.uom"].search(
            [("name", "=", package_type.length_uom_name)]
        )[0]
        weight_uom: UomUom = package.env["uom.uom"].search(
            [("name", "=", package_type.weight_uom_name)]
        )[0]

        length_in = length_uom._compute_quantity(package_type.packaging_length, inches)
        width_in = length_uom._compute_quantity(package_type.width, inches)
        height_in = length_uom._compute_quantity(package_type.height, inches)

        length_ft = length_uom._compute_quantity(package_type.packaging_length, feet)
        width_ft = length_uom._compute_quantity(package_type.width, feet)
        height_ft = length_uom._compute_quantity(package_type.height, feet)

        volume = length_ft * width_ft * height_ft
        long_side = max(length_in, width_in, height_in)

        shipping_weight = weight_uom._compute_quantity(package.shipping_weight, pounds)

        dimensions = BoxesDimensions(
            weight=shipping_weight,
            volume=volume,
            long_side=long_side,
        )
        return box, dimensions

    def _make_address(self, contact: ResPartner | ResCompany) -> dict[str, str]:
        return {
            "address1": contact.street or "",
            "address2": contact.street2 or "",
            "city": contact.city or "",
            "province": contact.state_id.code if contact.state_id else "",
            "postal_code": contact.zip or "",
        }

    def _get_contact_info(self, picking: StockPicking) -> tuple[str, str]:
        """Get phone and email with fallback to billing or parent."""
        partner = picking.partner_id
        phone = partner.phone
        email = partner.email

        # If missing, try billing address (partner_invoice_id from sale_id)
        if (not phone or not email) and picking.sale_id:
            billing = picking.sale_id.partner_invoice_id
            if billing and billing != partner:
                phone = phone or billing.phone
                email = email or billing.email

        # If still missing, try parent
        if (not phone or not email) and partner.parent_id:
            phone = phone or partner.parent_id.phone
            email = email or partner.parent_id.email

        # If still missing, try commercial partner
        if (not phone or not email) and partner.commercial_partner_id:
            phone = phone or partner.commercial_partner_id.phone
            email = email or partner.commercial_partner_id.email

        return phone or "", email or ""

    def _make_shipment_request(self, picking) -> ShippingRequestMulti:
        from_address = self._make_address(self._get_shipper(picking))
        to_address = self._make_address(picking.partner_id)
        boxes = []
        dims = []
        packages = picking._get_packages()
        for package in packages:
            box, dim = self._make_package(package)
            boxes.append(box)
            dims.append(dim)

        total_weight = sum(x.weight for x in dims)

        phone, email = self._get_contact_info(picking)

        pickup_date = self._get_pickup_date(picking.date_done, picking.carrier_id)

        data = ShippingRequestMulti(
            order_ref_number=self._get_order_ref(picking),
            from_address1=from_address["address1"],
            from_address2=from_address["address2"],
            from_city=from_address["city"],
            from_province=from_address["province"],
            from_postal_code=from_address["postal_code"],
            to_address1=to_address["address1"],
            to_address2=to_address["address2"],
            to_city=to_address["city"],
            to_province=to_address["province"],
            to_postal_code=to_address["postal_code"],
            client_name=picking.partner_id.name or "",
            name=picking.partner_id.name or "",
            phone=phone,
            email=email,
            instructions=picking.delivery_instructions or "",
            b2b="1" if picking.partner_id.is_company else "0",
            nb_items=len(boxes),
            delivery_date_time=pickup_date + timedelta(days=1),
            service="NEXTDAY",
            weight=total_weight,
            boxes=boxes,
            boxes_dimensions=dims,
            hand_to_hand=picking.obibox_hand_to_hand,
        )
        return data

    def _get_order_ref(self, operation: SaleOrder | StockPicking) -> str:
        ref = ""
        if isinstance(operation, SaleOrder):
            ref = operation.name
        elif isinstance(operation, StockPicking):
            ref = operation.shipping_reference or operation.origin or operation.name
        else:
            _logger.error("Unsupported operation type for order reference extraction.")
            return ""

        return ref.replace("/", "")

    def _make_rate_request(self, order: SaleOrder | StockPicking) -> RateRequest:
        if isinstance(order, StockPicking):
            boxes: list[Box] = []
            boxes_dimensions: list[BoxesDimensions] = []

            packages = order._get_packages()
            for package in packages:
                box, dim = self._make_package(package)
                boxes.append(box)
                boxes_dimensions.append(dim)

        else:
            boxes = [Box()]
            boxes_dimensions = [
                BoxesDimensions(
                    weight=5,
                    volume=0.578704,
                    long_side=10,
                )
            ]

        data = RateRequest(
            from_postal_code=self._get_shipper(order).zip or "",
            to_postal_code=self._get_postal_code(order),
            boxes=boxes,
            boxes_dimensions=boxes_dimensions,
        )
        return data

    def _get_label_data(self, trackings: list[Tracking]) -> dict:
        tracking_numbers = [tracking.tracking_number for tracking in trackings]

        return {
            "zpl": self._get_zpl_labels(tracking_numbers),
            "pdf": self._get_pdf_labels(tracking_numbers),
        }

    def _get_waybill(self, tracking: str, *, zpl: bool) -> str:
        params = (
            {"withWaybill": True, "zpl": True}
            if zpl
            else {
                "withWaybill": True,
                "pdf": True,
            }
        )
        resp = self._make_api_request(
            f"Order/GetShipmentInfo/{tracking}",
            params=params,
        )

        if not isinstance(resp, dict) or resp.get("errors"):
            raise ValidationError(
                self.env._(
                    "Could not get the label for tracking %(tracking)s: %(error)s",
                    tracking=tracking,
                    error=resp.get("errors") if isinstance(resp, dict) else resp,
                )
            )

        waybill = resp.get("Waybill")
        if not waybill:
            raise ValidationError(
                self.env._("No label returned for tracking %s", tracking)
            )
        return waybill

    def _get_zpl_labels(self, trackings: list[str]) -> str:
        labels = []

        for tracking in trackings:
            labels.append(self._get_waybill(tracking, zpl=True))

        return make_base64_data("".join(labels))

    def _get_pdf_labels(self, trackings: list[str]) -> str:
        labels = []
        for tracking in trackings:
            waybill = self._get_waybill(tracking, zpl=False)
            try:
                labels.append(base64_to_bytes(waybill))
            except (binascii.Error, ValueError) as error:
                raise ValidationError(
                    self.env._(
                        "Invalid PDF label data for tracking %s",
                        tracking,
                    )
                ) from error

        merged_pdfs = self.env["ir.actions.report"]._merge_pdfs(labels)
        return make_base64_data(merged_pdfs)

    @staticmethod
    def _get_next_pickup_date(
        from_date: date, pickup_day: str, pickup_hour: int
    ) -> date:
        next_date = from_date + relativedelta(weekday=days[pickup_day])
        if next_date == from_date and datetime.now().hour >= pickup_hour:
            next_date += timedelta(weeks=1)
        return next_date

    def _get_pickup_date(
        self, cuurrent_date: datetime, carrier: DeliveryCarrier
    ) -> datetime:
        schedules = carrier.schedule_ids
        if not schedules:
            raise ValueError(
                self.env._(
                    "Carrier %(name)s doesn't have any pickup schedules configured",
                    name=carrier.display_name,
                )
            )

        next_pickups: list[date] = []
        for schedule in schedules:
            pickup = self._get_next_pickup_date(
                cuurrent_date.date(), schedule.pickup_day, schedule.pickup_hour
            )
            if pickup >= cuurrent_date.date():
                next_pickups.append(pickup)

        if not next_pickups:
            raise ValueError(
                self.env._(
                    "Carrier %(name)s doesn't have any schedules in the future",
                    name=carrier.display_name,
                )
            )

        return datetime.combine(min(next_pickups), datetime.min.time())

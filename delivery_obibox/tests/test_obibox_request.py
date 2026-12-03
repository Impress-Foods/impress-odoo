import base64
import io
import logging
from datetime import datetime
from unittest.mock import patch

from freezegun import freeze_time

from odoo import tools
from odoo.exceptions import ValidationError

from ..models import schema
from ..models.obibox_request import make_base64_data
from .test_delivery_common import TestDeliveryCommon

_logger = logging.getLogger(__name__)


class TestObiboxRequest(TestDeliveryCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        company = cls.env["res.company"].browse([1])
        state = cls.env.ref("base.state_ca_qc")
        company.state_id = state

    def test_make_package_1_package(self):
        package = self.env["stock.package"].create({})
        package.package_type_id = self.package_type

        self.env["stock.quant"].create(
            {
                "product_id": self.productA.id,
                "quantity": 10,
                "package_id": package.id,
                "location_id": self.location.id,
                "in_date": datetime.now(),
            }
        )
        volume, long_side, weight = self.get_package_values(package)
        expected_box = schema.Box(Large=False, OverSize=False, ShipTo80=False)
        expected_dim = schema.BoxesDimensions(
            weight=weight, volume=volume, long_side=long_side
        )

        box, dim = self.sr._make_package(package)

        self.assertEqual(box, expected_box)
        self.assertEqual(dim, expected_dim)

    def test_make_package_2_packages(self):
        package_1 = self.env["stock.package"].create(
            {"package_type_id": self.package_type.id}
        )
        package_2 = package_1.copy()

        self.env["stock.quant"].create(
            {
                "product_id": self.productA.id,
                "quantity": 5,
                "package_id": package_1.id,
                "location_id": self.location.id,
                "in_date": datetime.now(),
            }
        )
        self.env["stock.quant"].create(
            {
                "product_id": self.productA.id,
                "quantity": 10,
                "package_id": package_2.id,
                "location_id": self.location.id,
                "in_date": datetime.now(),
            }
        )
        packages = [package_1, package_2]

        expected_dims = []
        expected_boxes = [
            schema.Box(Large=False, OverSize=False, ShipTo80=False) for _ in packages
        ]

        for package in packages:
            volume, long_side, weight = self.get_package_values(package)
            expected_dims.append(
                schema.BoxesDimensions(
                    volume=volume, weight=weight, long_side=long_side
                )
            )

        boxes = []
        dims = []
        for package in packages:
            box, dim = self.sr._make_package(package)
            boxes.append(box)
            dims.append(dim)

        self.assertEqual(boxes, expected_boxes)
        self.assertEqual(dims, expected_dims)

    def test_make_address_partner(self):
        expected_address = {
            "address1": self.partner.street,
            "address2": self.partner.street2,
            "city": self.partner.city,
            "province": self.partner.state_id.code,
            "postal_code": self.partner.zip,
        }

        address = self.sr._make_address(self.partner)
        self.assertEqual(address, expected_address)

    def test_make_address_company(self):
        partner = self.env["res.company"].browse([1])
        expected_address = {
            "address1": partner.street,
            "address2": partner.street2 or "",
            "city": partner.city,
            "province": partner.state_id.code,
            "postal_code": partner.zip,
        }

        address = self.sr._make_address(partner)
        self.assertEqual(address, expected_address)

    def test_get_order_ref_sale_order(self):
        so = self.env["sale.order"].create(
            {"partner_id": self.env["res.partner"].browse([1]).id}
        )

        expected_name = so.name

        name = self.sr._get_order_ref(so)
        self.assertEqual(name, expected_name)

    def test_get_order_ref_picking_no_origin(self):
        picking = self.env["stock.picking"].create(
            {
                "location_id": self.location.id,
                "location_dest_id": self.location.id,
                "picking_type_id": self.out.id,
            }
        )
        expected_name = picking.name.replace("/", "")

        name = self.sr._get_order_ref(picking)
        self.assertEqual(name, expected_name)

    def test_get_order_ref_picking_origin(self):
        picking = self.env["stock.picking"].create(
            {
                "origin": "TestOrigin",
                "location_id": self.location.id,
                "location_dest_id": self.location.id,
                "picking_type_id": self.out.id,
            }
        )
        expected_name = picking.origin
        name = self.sr._get_order_ref(picking)
        self.assertEqual(name, expected_name)

    def test_get_order_ref_picking_shipping_reference(self):
        """The shipping reference comes before the origin, without its slashes."""
        picking = self.env["stock.picking"].create(
            {
                "origin": "TestOrigin",
                "shipping_reference": "PO/123",
                "location_id": self.location.id,
                "location_dest_id": self.location.id,
                "picking_type_id": self.out.id,
            }
        )
        self.assertEqual(self.sr._get_order_ref(picking), "PO123")

    def test_shipper_contact_ships(self):
        """The carrier's shipper contact is the from address, instead of the company."""
        shipper = self.env["res.partner"].create(
            {
                "name": "Vendor Account",
                "is_company": True,
                "street": "2 boulevard du Compte",
                "city": "Laval",
                "zip": "H7T2Y5",
                "state_id": self.env.ref("base.state_ca_qc").id,
            }
        )
        self.obibox_method.shipper_contact_id = shipper
        picking = self.make_picking()
        picking.date_done = datetime.now()
        request = self.sr._make_shipment_request(picking)
        self.assertEqual(
            (request.from_address1, request.from_city, request.from_postal_code),
            ("2 boulevard du Compte", "Laval", "H7T2Y5"),
        )
        so = self.env["sale.order"].create({"partner_id": self.partner.id})
        self.assertEqual(self.sr._make_rate_request(so).from_postal_code, "H7T2Y5")

    @freeze_time(datetime(year=2025, month=7, day=15))
    def test_make_shipment_request(self):
        picking = self.make_picking(n_packages=2)
        picking.obibox_hand_to_hand = True
        packages = picking._get_packages()
        pack1 = packages[0]
        pack2 = packages[1]

        pack1_weight = self.package_w_uom._compute_quantity(
            pack1.shipping_weight, self.lb_uom
        )
        pack2_weight = self.package_w_uom._compute_quantity(
            pack2.shipping_weight, self.lb_uom
        )
        long_side = self.package_l_uom._compute_quantity(
            self.package_type.packaging_length, self.in_uom
        )
        volume = (
            self.package_l_uom._compute_quantity(
                self.package_type.packaging_length, self.ft_uom
            )
            ** 3
        )
        picking.date_done = datetime.now()

        total_weight = pack1_weight + pack2_weight
        boxes = [schema.Box(), schema.Box()]
        dim1 = schema.BoxesDimensions(
            weight=pack1_weight, long_side=long_side, volume=volume
        )
        dim2 = schema.BoxesDimensions(
            weight=pack2_weight, long_side=long_side, volume=volume
        )

        dims = [dim1, dim2]
        company = picking.company_id
        expected_shipping_request = schema.ShippingRequestMulti(
            order_ref_number=picking.name.replace("/", ""),
            from_address1=company.street,
            from_address2="",
            from_city=company.city,
            from_province=company.state_id.code,
            from_postal_code=company.zip,
            to_address1=self.partner.street,
            to_address2=self.partner.street2,
            to_city=self.partner.city,
            to_province=self.partner.state_id.code,
            to_postal_code=self.partner.zip,
            client_name=self.partner.name,
            name=self.partner.name,
            phone=self.partner.phone,
            email=self.partner.email,
            instructions="",
            b2b="0",
            nb_items=2,
            delivery_date_time=datetime(year=2025, month=7, day=17),
            service="NEXTDAY",
            weight=total_weight,
            boxes=boxes,
            boxes_dimensions=dims,
            hand_to_hand=True,
        )
        shipping_request = self.sr._make_shipment_request(picking)
        self.assertEqual(shipping_request, expected_shipping_request)

    def test_make_rate_request_sale_order(self):
        so = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
            }
        )
        expected_rate_request = schema.RateRequest(
            from_postal_code=so.company_id.zip,
            to_postal_code=self.partner.zip,
            boxes=[schema.Box()],
            boxes_dimensions=[
                schema.BoxesDimensions(weight=5, volume=0.578704, long_side=10)
            ],
        )

        rate_request = self.sr._make_rate_request(so)
        self.assertEqual(rate_request, expected_rate_request)

    def test_make_rate_request_picking(self):
        picking = self.make_picking(n_packages=2)
        packages = picking._get_packages()
        pack1 = packages[0]
        pack2 = packages[1]
        pack1_weight = self.package_w_uom._compute_quantity(
            pack1.shipping_weight, self.lb_uom
        )
        pack2_weight = self.package_w_uom._compute_quantity(
            pack2.shipping_weight, self.lb_uom
        )
        long_side = self.package_l_uom._compute_quantity(
            self.package_type.packaging_length, self.in_uom
        )
        volume = (
            self.package_l_uom._compute_quantity(
                self.package_type.packaging_length, self.ft_uom
            )
            ** 3
        )
        boxes = [schema.Box(), schema.Box()]
        dim1 = schema.BoxesDimensions(
            weight=pack1_weight, long_side=long_side, volume=volume
        )
        dim2 = schema.BoxesDimensions(
            weight=pack2_weight, long_side=long_side, volume=volume
        )

        dims = [dim1, dim2]

        expected_rate_request = schema.RateRequest(
            from_postal_code=picking.company_id.zip,
            to_postal_code=self.partner.zip,
            boxes=boxes,
            boxes_dimensions=dims,
        )
        rate_request = self.sr._make_rate_request(picking)
        self.assertEqual(rate_request, expected_rate_request)

    @freeze_time(datetime(2025, 7, 15, 10, 30, 0))
    def test_get_pickup_date_earlier(self):
        picking_date = datetime(year=2025, month=7, day=15)
        expected_date = datetime(year=2025, month=7, day=16)
        date = self.sr._get_pickup_date(picking_date, self.obibox_method)
        self.assertEqual(expected_date, date)

    @freeze_time(datetime(2025, 7, 16, 10, 30, 0))
    def test_get_pickup_date_day_of_before_cutoff(self):
        picking_date = datetime(year=2025, month=7, day=16)
        expected_date = datetime(year=2025, month=7, day=16)
        date = self.sr._get_pickup_date(picking_date, self.obibox_method)
        self.assertEqual(expected_date, date)

    @freeze_time(datetime(2025, 7, 16, 19, 30, 0))
    def test_get_pickup_date_day_of_after_cutoff(self):
        picking_date = datetime(year=2025, month=7, day=16)
        expected_date = datetime(year=2025, month=7, day=23)
        date = self.sr._get_pickup_date(picking_date, self.obibox_method)
        self.assertEqual(expected_date, date)

    @freeze_time(
        datetime(
            2025,
            7,
            17,
            10,
            30,
        )
    )
    def test_get_pickup_date_later(self):
        picking_date = datetime(year=2025, month=7, day=17)
        expected_date = datetime(year=2025, month=7, day=23)
        date = self.sr._get_pickup_date(picking_date, self.obibox_method)
        self.assertEqual(expected_date, date)

    @freeze_time(
        datetime(
            2025,
            7,
            17,
            10,
            30,
        )
    )
    def test_get_pickup_date_multiple_pickups(self):
        method = self.env["delivery.carrier"].create(
            {
                "name": "Obibox",
                "delivery_type": "obibox",
                "integration_level": "rate_and_ship",
                "product_id": self.obibox_method.product_id.id,
                "obibox_api_key": "test_api_key",
                "obibox_username": "test_username",
                "obibox_label_format": "zpl",
                "schedule_ids": [
                    (
                        0,
                        0,
                        {
                            "pickup_day": "wed",
                            "pickup_hour": 15,
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "pickup_day": "fri",
                            "pickup_hour": 15,
                        },
                    ),
                ],
            }
        )

        picking_date = datetime(year=2025, month=7, day=17)
        expected_date = datetime(year=2025, month=7, day=18)
        date = self.sr._get_pickup_date(picking_date, method)
        self.assertEqual(expected_date, date)

    @freeze_time(
        datetime(
            2025,
            7,
            17,
            10,
            30,
        )
    )
    def test_get_pickup_date_multiple_pickups_week_rollover(self):
        method = self.env["delivery.carrier"].create(
            {
                "name": "Obibox",
                "delivery_type": "obibox",
                "integration_level": "rate_and_ship",
                "product_id": self.obibox_method.product_id.id,
                "obibox_api_key": "test_api_key",
                "obibox_username": "test_username",
                "obibox_label_format": "zpl",
                "schedule_ids": [
                    (
                        0,
                        0,
                        {
                            "pickup_day": "wed",
                            "pickup_hour": 15,
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "pickup_day": "mon",
                            "pickup_hour": 15,
                        },
                    ),
                ],
            }
        )

        picking_date = datetime(year=2025, month=7, day=17)
        expected_date = datetime(year=2025, month=7, day=21)
        date = self.sr._get_pickup_date(picking_date, method)
        self.assertEqual(expected_date, date)

    def test_make_destination_fallback_sibling_billing(self):
        """Test fallback to billing info when Shipping and Billing are siblings."""
        # Create Main Customer
        main_customer = self.env["res.partner"].create({"name": "Main Corp"})

        # Create Billing Address (sibling of Shipping)
        billing_partner = self.env["res.partner"].create(
            {
                "parent_id": main_customer.id,
                "name": "Billing Address",
                "phone": "555-BILL",
                "email": "bill@corp.com",
                "type": "invoice",
            }
        )

        # Create Shipping Address (sibling of Billing)
        delivery_partner = self.env["res.partner"].create(
            {
                "parent_id": main_customer.id,
                "name": "Shipping Address",
                "type": "delivery",
                "street": "123 Shipping St",
                "city": "Ship City",
                "state_id": self.partner.state_id.id,
                "country_id": self.partner.country_id.id,
                "zip": "S1S1S1",
            }
        )

        # Create SO to link them properly
        so = self.env["sale.order"].create(
            {
                "partner_id": main_customer.id,
                "partner_invoice_id": billing_partner.id,
                "partner_shipping_id": delivery_partner.id,
            }
        )

        # Create Picking from SO
        picking = self.make_picking(contact=delivery_partner)
        picking.sale_id = so.id  # Ensure sale_id is set
        picking.date_done = datetime.today()
        # Check request info
        request: schema.ShippingRequestMulti = self.sr._make_shipment_request(picking)
        self.assertEqual(request.phone, "555-BILL")
        self.assertEqual(request.email, "bill@corp.com")
        # Ensure address is still from delivery partner
        self.assertEqual(request.to_address1, "123 Shipping St")

    def test_make_base64_data(self):
        expected = base64.b64encode(b"label").decode()

        self.assertEqual(expected, make_base64_data("label"))
        self.assertEqual(expected, make_base64_data(b"label"))
        self.assertEqual(expected, make_base64_data(io.BytesIO(b"label")))

    @patch(
        "odoo.addons.delivery_obibox.models.obibox_request.ObiboxProvider._make_api_request"
    )
    def test_get_zpl_labels(self, mock_api):
        mock_api.side_effect = [
            {"Waybill": "^XA^FDLabel1^FS^XZ"},
            {"Waybill": "^XA^FDLabel2^FS^XZ"},
        ]

        result = self.sr._get_zpl_labels(["tracking1", "tracking2"])

        self.assertEqual(
            "^XA^FDLabel1^FS^XZ^XA^FDLabel2^FS^XZ",
            base64.b64decode(result).decode(),
        )
        self.assertEqual(2, mock_api.call_count)

    @patch(
        "odoo.addons.delivery_obibox.models.obibox_request.ObiboxProvider._make_api_request"
    )
    def test_get_pdf_labels(self, mock_api):
        pdf = tools.file_open("base/tests/minimal.pdf", "rb").read()
        waybill = base64.b64encode(pdf).decode()
        mock_api.side_effect = [{"Waybill": waybill}, {"Waybill": waybill}]

        result = self.sr._get_pdf_labels(["tracking1", "tracking2"])

        merged = base64.b64decode(result)
        self.assertTrue(merged.startswith(b"%PDF"))
        reader = tools.pdf.OdooPdfFileReader(io.BytesIO(merged))
        self.assertEqual(2, reader.getNumPages())
        self.assertEqual(2, mock_api.call_count)

    @patch(
        "odoo.addons.delivery_obibox.models.obibox_request.ObiboxProvider._make_api_request"
    )
    def test_get_zpl_labels_api_error(self, mock_api):
        mock_api.return_value = {"errors": {"message": "service unavailable"}}

        with self.assertRaises(ValidationError):
            self.sr._get_zpl_labels(["tracking1"])

    @patch(
        "odoo.addons.delivery_obibox.models.obibox_request.ObiboxProvider._make_api_request"
    )
    def test_get_zpl_labels_missing_waybill(self, mock_api):
        mock_api.return_value = {"Waybill": ""}

        with self.assertRaises(ValidationError):
            self.sr._get_zpl_labels(["tracking1"])

    @patch(
        "odoo.addons.delivery_obibox.models.obibox_request.ObiboxProvider._make_api_request"
    )
    def test_get_pdf_labels_invalid_base64(self, mock_api):
        mock_api.return_value = {"Waybill": "abc"}

        with self.assertRaises(ValidationError):
            self.sr._get_pdf_labels(["tracking1"])

"""What Costco accepted at certification, held against today's code.

The files in ``data/certification`` come from the certification run with Rithum
(2026-10-29 to 2026-11-02, test plan "Supplier Test Plan - Costco (CA)"). The
inbound ones are Rithum's test orders; the outbound ones are files we sent that
Costco accepted with a 997. Every person and address in them is fictional.

The outbound files are rebuilt here from the values they hold and must come out
byte for byte the same, but for one deliberate change: the sub-element separator
of the interchange header (ISA16) is ">" since certification, where it was ":".
"""

import base64
from contextlib import ExitStack
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest import mock

import pytz

from odoo import fields
from odoo.tests.common import TransactionCase
from odoo.tools import file_path

from odoo.addons.edi_x12.x12 import outbound, tset_997
from odoo.addons.edi_x12.x12.engine import validate_document
from odoo.addons.edi_x12.x12.reading import isa_fields, segments

from ..documents import tset_846, tset_856
from .maps import MAP_PATH

DATA = Path(__file__).parent / "data" / "certification"
TORONTO = pytz.timezone("America/Toronto")
COSTCO_ID = "4253138601CHQT"
OUR_ID = "203329016T"
ISA16 = 104  # position of the sub-element separator in the fixed-width ISA
WAREHOUSE = "IMPFOODS"
TRACKING = ("1Z999AA10123456784", "1Z5338FF0107231059")


def _file(name: str) -> str:
    with open(DATA / name, encoding="cp1252", newline="") as handle:
        return handle.read()


def _as_sent_today(accepted: str) -> str:
    """The accepted file with today's sub-element separator."""
    return accepted[:ISA16] + outbound.COMPONENT_SEPARATOR + accepted[ISA16 + 1 :]


def _envelope(accepted: str) -> outbound.Envelope:
    """The envelope the accepted file was sent with."""
    isa = isa_fields(accepted)
    gs = segments(accepted)[1]
    return outbound.Envelope(
        sender_id=isa[6].strip(),
        receiver_id=isa[8].strip(),
        control_number=int(isa[13]),
        production=isa[15] == "P",
        sent_at=datetime.strptime(isa[9] + isa[10], "%y%m%d%H%M"),
        interchange_version=isa[12],
        functional_version=gs[8],
        functional_id=gs[1],
        sender_qualifier=isa[5],
        receiver_qualifier=isa[7],
    )


def _with_control_number_of(generated: str, accepted: str) -> str:
    """``generated`` with the control numbers of ``accepted``.

    The control number is a counter: it depends on how many files went out before,
    not on the shipment.
    """
    positions = {"ISA": 13, "GS": 6, "GE": 2, "IEA": 2}
    theirs = {}
    for segment in accepted.split("~"):
        values = segment.strip().split("*")
        if values[0] in positions:
            theirs[values[0]] = values[positions[values[0]]]
    rebuilt = []
    for segment in generated.split("~"):
        values = segment.lstrip().split("*")
        if values[0] in positions:
            values[positions[values[0]]] = theirs[values[0]]
            segment = segment[: len(segment) - len(segment.lstrip())] + "*".join(values)
        rebuilt.append(segment)
    return "~".join(rebuilt)


def _toronto(*parts: int) -> datetime:
    return TORONTO.localize(datetime(*parts))


class TestCertifiedFiles(TransactionCase):
    """Each kind of file we send, against one Costco accepted."""

    def _render(self, name: str, body, tset: str, map_path: str = MAP_PATH) -> None:
        accepted = _file(name)
        tree = outbound.interchange(_envelope(accepted), body, tset, "0001")
        self.assertEqual(outbound.render(tree, map_path), _as_sent_today(accepted))

    def _shipment(self, name: str, **values) -> None:
        confirmation = tset_856.ShipmentConfirmation(**values)
        self._render(name, tset_856.build_body(confirmation), tset_856.TSET)

    def test_one_line_in_one_box(self):
        self._shipment(
            "out_856_one_box.x12",
            shipment_id="WH/OUT/00016",
            po_number="00000155675515",
            created_at=_toronto(2026, 10, 30, 10, 3),
            invoice_number="S00109",
            shipping_method="UPSN_CG",
            weight=Decimal("616.2"),
            warehouse=WAREHOUSE,
            shipped_at=_toronto(2026, 10, 30, 10, 3),
            shipped=(
                tset_856.ShippedItem(
                    "01", "88880501", "99990501", Decimal(5), TRACKING[:1]
                ),
            ),
        )

    def test_one_unit_in_two_boxes(self):
        # Test case 7: two boxes, two tracking numbers, one unit.
        self._shipment(
            "out_856_one_item_two_boxes.x12",
            shipment_id="WH/OUT/00017",
            po_number="00000155675521",
            created_at=_toronto(2026, 10, 30, 10, 13),
            invoice_number="S00112",
            shipping_method="UPSN_CG",
            weight=Decimal("123.24"),
            warehouse=WAREHOUSE,
            shipped_at=_toronto(2026, 10, 30, 10, 13),
            shipped=(
                tset_856.ShippedItem(
                    "01", "88880701", "99990701", Decimal(1), TRACKING
                ),
            ),
        )

    def test_nine_lines_in_one_box(self):
        # Test case 9: line 10 was cancelled before the rest shipped.
        items = tuple(
            tset_856.ShippedItem(
                f"{n:02d}",
                f"888809{n:02d}",
                f"999909{n:02d}",
                Decimal(11 - n),
                TRACKING[1:],
            )
            for n in range(1, 10)
        )
        self._shipment(
            "out_856_ten_lines.x12",
            shipment_id="WH/OUT/00018",
            po_number="00000155675527",
            created_at=_toronto(2026, 10, 30, 10, 24),
            invoice_number="S00111",
            shipping_method="UPSN_CG",
            weight=Decimal("6654.88"),
            warehouse=WAREHOUSE,
            shipped_at=_toronto(2026, 10, 30, 10, 24),
            shipped=items,
        )

    def test_a_cancellation_of_two_lines(self):
        self._shipment(
            "out_856_cancel_two_lines.x12",
            shipment_id="COSTCO-CXL/00003",
            po_number="00000155675512",
            created_at=_toronto(2026, 10, 30, 10, 0),
            cancelled=(
                tset_856.CancelledItem(
                    "01", "88880401", "99990401", Decimal(3), "merchant_request"
                ),
                tset_856.CancelledItem(
                    "02", "88880402", "99990402", Decimal(1), "merchant_request"
                ),
            ),
        )

    def test_a_backorder_notice(self):
        # Sent after the end of daylight saving time: the time code is EST's.
        self._shipment(
            "out_856_backorder.x12",
            shipment_id="WH/OUT/00020-BO",
            po_number="00000155690503",
            created_at=_toronto(2026, 11, 2, 10, 25),
            backordered=(
                tset_856.BackorderedItem(
                    "02", "88880602", "99990602", Decimal(3), _toronto(2026, 11, 7)
                ),
            ),
        )

    def test_the_inventory(self):
        accepted = _file("out_846_inventory.x12")
        advice = self._advice(segments(accepted))
        self._render(
            "out_846_inventory.x12", tset_846.build_body(advice), tset_846.TSET
        )

    def _advice(self, segs: list[list[str]]) -> tset_846.InventoryAdvice:
        """The inventory the accepted file reports, item by item."""
        items, current = [], None
        for seg in segs:
            tag = seg[0]
            if tag == "BIA":
                report_number, created_on = seg[3], datetime.strptime(seg[4], "%Y%m%d")
            elif tag == "REF" and seg[1] == "IO":
                merchant = seg[2]
            elif tag == "LIN":
                current = {"vendor_sku": seg[3], "buyer_sku": seg[5], "stock": []}
                items.append(current)
            elif tag == "PID":
                current["description"] = seg[5]
            elif tag == "DTM" and seg[1] == "036":
                current["discontinued_on"] = datetime.strptime(seg[2], "%Y%m%d").date()
            elif tag == "REF" and seg[1] == "WS":
                current["stock"].append(tset_846.WarehouseStock(seg[2], int(seg[3])))
        return tset_846.InventoryAdvice(
            report_number=report_number,
            created_on=created_on.date(),
            merchant=merchant,
            items=tuple(
                tset_846.InventoryItem(**{**item, "stock": tuple(item["stock"])})
                for item in items
            ),
        )

    def test_the_acknowledgment_of_six_orders(self):
        received = _file("in_850_six_orders.x12")
        accepted = _file("out_997_six_orders.x12")
        text = tset_997.acknowledge(
            received,
            validate_document(received, MAP_PATH),
            _envelope(accepted),
            file_path("edi_rithum/x12_maps"),
        )
        self.assertEqual(text, _as_sent_today(accepted))


EXPECTED_ORDERS = {
    "00000155675503": {
        "ship_to": ("John Doe", "1 Place Ville Marie", "", "Montreal", "H3B3W7", "QC"),
        "contact": ("555-555-5555", "johndoe@sample.com"),
        "method": "UPSN_CG",
        "lines": [("01", "88880101", 3.0, 25.0, "99990101")],
    },
    "00000155675506": {
        "ship_to": ("Jane Smith", "2 Bay St", "", "Toronto", "M5H2T7", "ON"),
        "contact": ("555-555-5555", "janesmith@sample.com"),
        "method": "UNSP",
        "lines": [("06", "88880201", 2.0, 9.0, "99990201")],
    },
    "00000155675509": {
        "ship_to": ("Tom Smith", "3 Airport Road", "", "Regina", "S4W1A3", "SK"),
        "contact": ("555-555-5555", ""),
        "method": "UPSC_ND",
        "lines": [
            ("03", "88880301", 2.0, 8.0, "99990301"),
            ("05", "88880302", 1.0, 3.0, "99990302"),
        ],
    },
    "00000155675512": {
        "ship_to": (
            "Joe Sample",
            "Care of: Jane Sample",
            "4 Kingsway",
            "Burnaby",
            "V5H1Z9",
            "BC",
        ),
        "contact": ("555-555-5555", ""),
        "method": "UPSN_CG",
        "lines": [
            ("01", "88880401", 3.0, 10.0, "99990401"),
            ("02", "88880402", 1.0, 5.0, "99990402"),
        ],
    },
    "00000155675515": {
        "ship_to": ("Mary Doe", "5 West Broadway", "", "Vancouver", "V6J1Z2", "BC"),
        "contact": ("555-555-5555", "marydoe@sample.com"),
        "method": "CG",
        "lines": [
            ("01", "88880501", 5.0, 75.0, "99990501"),
            ("04", "88880502", 2.0, 12.5, "99990502"),
        ],
    },
    "00000155675518": {
        "ship_to": ("Lisa Smith", "6 West Pender St", "", "Sainte-Foy", "G2E3L9", "QC"),
        "contact": ("555-555-5555", ""),
        "method": "UPSN_PM",
        "lines": [
            ("01", "88880601", 5.0, 3.0, "99990601"),
            ("02", "88880602", 3.0, 35.0, "99990602"),
        ],
    },
    "00000155675521": {
        "ship_to": ("Mary Johnson", "7 Dundas St", "", "London", "N6B3L1", "ON"),
        "contact": ("555-555-5555", "maryjohnson@sample.com"),
        "method": "FEDX_CG",
        "lines": [("01", "88880701", 3.0, 15.0, "99990701")],
    },
    "00000155675524": {
        "ship_to": (
            "Jim Smith",
            "Apartment 8",
            "8 Hurontario St",
            "Sainte-Foy",
            "G2E3L9",
            "QC",
        ),
        "contact": ("555-555-5555", ""),
        "method": "UPSET_CG",
        "lines": [("01", "88880801", 5.0, 75.0, "99990801")],
    },
    "00000155675527": {
        "ship_to": (
            "Mike Jones",
            "Suite 9 - High Towers",
            "9 Jasper Ave",
            "Edmonton",
            "T5J2B8",
            "AB",
        ),
        "contact": ("555-555-5555", ""),
        "method": "UPSN_CG",
        "lines": [
            (f"{n:02d}", f"888809{n:02d}", float(11 - n), 1.5 + n / 2, f"999909{n:02d}")
            for n in range(1, 11)
        ],
    },
    "00000155690503": {
        "ship_to": ("Lisa Smith", "6 West Pender St", "", "Sainte-Foy", "G2E3L9", "QC"),
        "contact": ("555-555-5555", ""),
        "method": "UPSN_PM",
        "lines": [
            ("01", "88880601", 5.0, 3.0, "99990601"),
            ("02", "88880602", 3.0, 35.0, "99990602"),
        ],
    },
}


class TestCertifiedOrders(TransactionCase):
    """Rithum's test orders, received the way production receives them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.backend = cls.env.ref("edi_rithum.rithum_backend")
        cls.backend.x12_timezone = "America/Toronto"
        cls.backend.write({"x12_sender_id": OUR_ID, "x12_production": False})
        cls.env.ref("edi_rithum_costco.rithum_partner_costco").x12_id = COSTCO_ID
        # Rithum's files leave the ship-to country out: it comes from the customer.
        customer = cls.env["res.partner"].create(
            {"name": "Costco Canada", "country_id": cls.env.ref("base.ca").id}
        )
        cls.customer = customer
        cls.env["res.partner.id_number"].create(
            {
                "partner_id": customer.id,
                "category_id": cls.env.ref("edi_x12.id_category_x12").id,
                "name": COSTCO_ID,
            }
        )
        cls.env.ref("uom.product_uom_unit").unece_code = "C62"
        codes = {
            line[1] for order in EXPECTED_ORDERS.values() for line in order["lines"]
        }
        products = cls.env["product.product"].create(
            [
                {"name": f"Product {code}", "default_code": code}
                for code in sorted(codes)
            ]
        )
        # Test case 7 ships one unit in two boxes: a kit whose two components
        # travel apart.
        cls.kit = products.filtered(lambda p: p.default_code == "88880701")
        cls.halves = cls.env["product.product"].create(
            [{"name": f"Half {n}", "default_code": f"88880701-{n}"} for n in (1, 2)]
        )
        cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": cls.kit.product_tmpl_id.id,
                "type": "phantom",
                "bom_line_ids": [
                    (0, 0, {"product_id": half.id, "product_qty": 1})
                    for half in cls.halves
                ],
            }
        )
        # As at certification: weights in pounds, our warehouse as Costco knows it.
        cls.env["ir.config_parameter"].set_param("product.weight_in_lbs", "1")
        cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        ).costco_warehouse_code = WAREHOUSE
        # One delivery method with a code Costco uses; the other codes have none.
        cls.ground = cls.env["delivery.carrier"].create(
            {
                "name": "UPS Ground for Costco",
                "delivery_type": "fixed",
                "product_id": cls.env["product.product"]
                .create({"name": "UPS Ground", "type": "service"})
                .id,
                "costco_shipping_method": "UPSN_CG",
            }
        )
        cls.files = [
            cls._receive(name)
            for name in (
                "in_850_six_orders.x12",
                "in_850_three_orders.x12",
                "in_850_one_order.x12",
            )
        ]

    @classmethod
    def _receive(cls, name: str):
        record = cls.backend.create_record(
            "rithum_in",
            {
                "exchange_filename": name,
                "exchange_file": base64.b64encode((DATA / name).read_bytes()),
                "edi_exchange_state": "input_received",
            },
        )
        # As the receive job does: the orders of the file are processed inline.
        record.with_context(x12_in_job=True).action_exchange_process()
        return record

    def test_every_file_and_order_is_processed(self):
        for record in self.files:
            self.assertEqual(record.edi_exchange_state, "input_processed")
        children = self.env["edi.exchange.record"].search(
            [
                ("parent_id", "in", [f.id for f in self.files]),
                ("type_id.code", "=", "costco_850_in"),
            ]
        )
        self.assertEqual(len(children), 10)
        self.assertEqual(
            set(children.mapped("edi_exchange_state")), {"input_processed"}
        )

    def test_the_orders_match_what_costco_ordered(self):
        orders = self.env["sale.order"].search(
            [("client_order_ref", "in", list(EXPECTED_ORDERS))]
        )
        self.assertEqual(
            sorted(orders.mapped("client_order_ref")), sorted(EXPECTED_ORDERS)
        )
        for order in orders:
            expected = EXPECTED_ORDERS[order.client_order_ref]
            with self.subTest(po=order.client_order_ref):
                ship_to = order.partner_shipping_id
                self.assertEqual(
                    (
                        ship_to.name,
                        ship_to.street,
                        ship_to.street2 or "",
                        ship_to.city,
                        ship_to.zip,
                        ship_to.state_id.code,
                    ),
                    expected["ship_to"],
                )
                self.assertEqual(ship_to.country_id.code, "CA")
                self.assertEqual(
                    (ship_to.phone or "", ship_to.email or ""), expected["contact"]
                )
                self.assertEqual(order.costco_shipping_method, expected["method"])
                self.assertEqual(order.state, "sale")
                lines = sorted(
                    (
                        line.edi_id,
                        line.product_id.default_code,
                        line.product_uom_qty,
                        line.price_unit,
                        line.costco_sku,
                    )
                    for line in order.order_line
                )
                self.assertEqual(lines, expected["lines"])

    def test_each_order_keeps_its_earliest_ship_by_and_arrival_dates(self):
        expected = {
            "00000155690503": (date(2026, 11, 1), False),
            "00000155675509": (date(2026, 10, 29), date(2026, 11, 1)),
            "00000155675512": (date(2026, 10, 29), False),
            "00000155675515": (date(2026, 10, 29), date(2026, 11, 1)),
            "00000155675518": (date(2026, 10, 29), False),
            "00000155675527": (False, False),
            "00000155675521": (date(2026, 10, 29), False),
            "00000155675503": (date(2026, 10, 29), False),
            "00000155675506": (date(2026, 10, 29), date(2026, 11, 1)),
            "00000155675524": (date(2026, 10, 29), False),
        }
        orders = self.env["sale.order"].search(
            [("client_order_ref", "in", list(expected))]
        )
        for order in orders:
            with self.subTest(po=order.client_order_ref):
                self.assertEqual(
                    (order.costco_ship_by_date, order.costco_arrive_by_date),
                    expected[order.client_order_ref],
                )
                self.assertEqual(
                    order.picking_ids.mapped("costco_ship_by_date"),
                    [order.costco_ship_by_date] * len(order.picking_ids),
                )
        self.assertEqual(len(orders), len(expected))

    def _orders(self):
        orders = self.env["sale.order"].search(
            [("client_order_ref", "in", list(EXPECTED_ORDERS))]
        )
        self.assertEqual(len(orders), len(EXPECTED_ORDERS))
        return orders

    def test_each_order_is_dated_from_midnight_of_costcos_day_in_toronto(self):
        """BEG05, kept through the confirmation of the order."""
        ordered_on = {
            "00000155690503": date(2026, 10, 31),
            "00000155675518": date(2026, 10, 28),
        }
        for order in self._orders():
            day = ordered_on.get(order.client_order_ref, date(2026, 10, 27))
            midnight = TORONTO.localize(datetime.combine(day, datetime.min.time()))
            with self.subTest(po=order.client_order_ref):
                self.assertEqual(
                    order.date_order,
                    midnight.astimezone(pytz.utc).replace(tzinfo=None),
                )

    def test_each_order_is_costcos_and_its_delivery_carries_the_po(self):
        costco = self.env.ref("edi_rithum_costco.rithum_partner_costco")
        for order in self._orders():
            with self.subTest(po=order.client_order_ref):
                self.assertEqual(order.partner_id, self.customer)
                self.assertEqual(order.rithum_partner_id, costco)
                self.assertTrue(order._costco_is_order())
                self.assertEqual(
                    order.origin_exchange_record_id.type_id.code, "costco_850_in"
                )
                self.assertEqual(len(order.picking_ids), 1)
                self.assertEqual(
                    order.picking_ids.shipping_reference, order.client_order_ref
                )

    def test_each_order_takes_the_delivery_method_of_its_costco_code(self):
        for order in self._orders():
            with self.subTest(po=order.client_order_ref):
                if order.costco_shipping_method == "UPSN_CG":
                    self.assertEqual(order.carrier_id, self.ground)
                    self.assertEqual(order.picking_ids.carrier_id, self.ground)
                    self.assertFalse(order.activity_ids)
                else:
                    self.assertFalse(order.carrier_id)
                    self.assertIn(
                        order.costco_shipping_method, str(order.activity_ids.note)
                    )

    def test_every_ordered_product_is_bound_with_its_costco_sku(self):
        expected = {
            (line[1], line[4])
            for order in EXPECTED_ORDERS.values()
            for line in order["lines"]
        }
        bindings = self.env["edi.rithum.costco.product"].search(
            [("backend_id", "=", self.backend.id)]
        )
        self.assertEqual(
            {(b.product_id.default_code, b.costco_sku) for b in bindings}, expected
        )

    # What we sent for these orders, rebuilt from the orders themselves

    def _order_of(self, po: str, name: str):
        order = self._orders().filtered(lambda o: o.client_order_ref == po)
        order.name = name
        return order

    def _rename(self, record, name: str) -> None:
        """Give ``record`` its certification name, which another may hold here."""
        self.env[record._name].search([("name", "=", name)]).name = f"{name}-OLD"
        record.name = name

    def _at(self, moment: datetime):
        """Odoo's clock at ``moment`` (UTC), and no upload."""
        stack = ExitStack()
        stack.enter_context(
            mock.patch.object(fields.Datetime, "now", return_value=moment)
        )
        stack.enter_context(
            mock.patch.object(self.env.registry["edi.backend"], "exchange_send")
        )
        return stack

    def _ship(self, order, name, boxes, tracking, at: datetime):
        """Pack ``boxes`` (each {item number: units, weight}), validate at ``at``."""
        picking = order.picking_ids.filtered(lambda p: p.state != "done")
        self._rename(picking, name)
        picking.move_line_ids.unlink()
        for contents in boxes:
            package = self.env["stock.package"].create(
                {"shipping_weight": contents.pop("weight")}
            )
            for code, quantity in contents.items():
                move = picking.move_ids.filtered(
                    lambda m, code=code: m.product_id.default_code == code
                )
                vals = move._prepare_move_line_vals(quantity=quantity)
                vals["result_package_id"] = package.id
                self.env["stock.move.line"].create(vals)
        picking.move_ids.picked = True
        picking.write(
            {"carrier_id": self.ground.id, "carrier_tracking_ref": "+".join(tracking)}
        )
        with self._at(at):
            picking.with_context(
                skip_immediate=True, skip_backorder=True
            ).button_validate()
        self.assertEqual(picking.state, "done")
        return picking

    def _sent(self, records, type_code: str):
        record = records.filtered(lambda r: r.type_id.code == type_code)
        self.assertEqual(len(record), 1)
        self.assertFalse(record.exchange_error, record.exchange_error)
        return base64.b64decode(record.exchange_file).decode("cp1252")

    def _assert_as_accepted(self, generated: str, name: str) -> None:
        accepted = _as_sent_today(_file(name))
        self.assertEqual(_with_control_number_of(generated, accepted), accepted)

    def _cancel(self, order, quantities: dict[str, float], name: str, at):
        action = order.action_costco_cancel()
        cancellation = self.env["edi.rithum.costco.cancellation"].create(
            {
                "order_id": action["context"]["default_order_id"],
                "reason_id": self.env.ref(
                    "edi_rithum_costco.cancel_reason_merchant_request"
                ).id,
                "line_ids": action["context"]["default_line_ids"],
            }
        )
        for line in cancellation.line_ids:
            line.quantity = quantities.get(line.sale_line_id.edi_id, 0)
        cancellation.name = name
        with self._at(at):
            cancellation.action_confirm()
        return cancellation

    def test_one_line_in_one_box_is_confirmed_as_costco_accepted_it(self):
        order = self._order_of("00000155675515", "S00109")
        picking = self._ship(
            order,
            "WH/OUT/00016",
            [{"88880501": 5, "weight": 616.2}],
            ("1Z999AA10123456784",),
            datetime(2026, 10, 30, 14, 3),
        )
        text = self._sent(picking.exchange_record_ids, "costco_856_out")
        self._assert_as_accepted(text, "out_856_one_box.x12")

    def test_one_unit_in_two_boxes_is_confirmed_as_costco_accepted_it(self):
        order = self._order_of("00000155675521", "S00112")
        picking = self._ship(
            order,
            "WH/OUT/00017",
            [
                {"88880701-1": 1, "weight": 61.62},
                {"88880701-2": 1, "weight": 61.62},
            ],
            TRACKING,
            datetime(2026, 10, 30, 14, 13),
        )
        text = self._sent(picking.exchange_record_ids, "costco_856_out")
        self._assert_as_accepted(text, "out_856_one_item_two_boxes.x12")

    def test_nine_lines_after_a_cancelled_tenth_are_confirmed_as_accepted(self):
        order = self._order_of("00000155675527", "S00111")
        self._cancel(order, {"10": 1}, "COSTCO-CXL/00099", datetime(2026, 10, 30, 14))
        box = {f"888809{n:02d}": 11 - n for n in range(1, 10)}
        box["weight"] = 6654.88
        picking = self._ship(
            order,
            "WH/OUT/00018",
            [box],
            ("1Z5338FF0107231059",),
            datetime(2026, 10, 30, 14, 24),
        )
        text = self._sent(picking.exchange_record_ids, "costco_856_out")
        self._assert_as_accepted(text, "out_856_ten_lines.x12")

    def test_a_cancellation_of_two_lines_is_sent_as_costco_accepted_it(self):
        order = self._order_of("00000155675512", "S00110")
        cancellation = self._cancel(
            order,
            {"01": 3, "02": 1},
            "COSTCO-CXL/00003",
            datetime(2026, 10, 30, 14, 0),
        )
        text = self._sent(cancellation.exchange_record_ids, "costco_cancel_out")
        self._assert_as_accepted(text, "out_856_cancel_two_lines.x12")

    def test_a_backorder_notice_is_sent_as_costco_accepted_it(self):
        order = self._order_of("00000155690503", "S00113")
        # The backorder Odoo creates at validation was WH/OUT/00020: the notice
        # is named after it.
        picking_type = order.picking_ids.picking_type_id
        self.env["stock.picking"].search(
            [("name", "=", "WH/OUT/00020")]
        ).name = "WH/OUT/00020-OLD"
        picking_type.sequence_id.number_next_actual = 20
        self._ship(
            order,
            "WH/OUT/00019",
            [{"88880601": 5, "weight": 10.0}],
            ("1Z999AA10123456784",),
            datetime(2026, 11, 2, 15, 25),
        )
        records = self.env["edi.exchange.record"].search(
            [
                ("model", "=", "stock.picking"),
                ("res_id", "in", order.picking_ids.ids),
            ]
        )
        text = self._sent(records, "costco_backorder_out")
        self._assert_as_accepted(text, "out_856_backorder.x12")

    def test_the_descriptions_keep_both_languages_and_their_accents(self):
        line = self.env["sale.order.line"].search(
            [("order_id.client_order_ref", "=", "00000155675503")]
        )
        self.assertEqual(
            line.name,
            "Sample item description for line 1\n"
            "C'est l'examen pour toutes les charactres Francais - "
            "âàçêëéèîïôùüÂÀÇÊËÉÈÎÏÔÙÛÜ",
        )

    def test_each_file_is_acknowledged_as_accepted(self):
        for record in self.files:
            with self.subTest(file=record.exchange_filename):
                ack = record.ack_exchange_id
                self.assertTrue(ack)
                text = ack._get_file_content()
                self.assertIn("AK9*A*", text)
                self.assertNotIn("AK5*R", text)

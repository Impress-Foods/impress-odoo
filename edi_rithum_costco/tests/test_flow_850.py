"""Inbound 850 flow: a purchase order creates a sale order, and bad input is refused."""

from datetime import datetime

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase

from odoo.addons.edi_x12.x12 import outbound
from odoo.addons.edi_x12.x12.simple_xml import Loop, Segment

from .maps import MAP_PATH

SENDER = "COSTCOTEST00001"
SCHEME = "X12"


def _contact(phone: str, email: str) -> list[Segment]:
    """A PER with the recipient's phone and email, as Costco sends it."""
    values = {"PER01": "BD"}
    if phone:
        values |= {"PER03": "TE", "PER04": phone}
    if email:
        values |= {"PER07" if phone else "PER05": "EM"}
        values["PER08" if phone else "PER06"] = email
    return [Segment("PER", values)] if len(values) > 1 else []


def _order_text(
    po_number="PO-7741",
    vendor_sku="999999",
    ship_to=True,
    ship_to_country="US",
    ship_to_state="AK",
    packing_language="",
    quantity="2",
    ship_to_name="SHIP TO",
    street="1 MAIN ST",
    street2="",
    phone="",
    email="",
) -> str:
    nodes = [
        Segment(
            "BEG",
            {"BEG01": "00", "BEG02": "SA", "BEG03": po_number, "BEG05": "20200310"},
        ),
        Segment("REF", {"REF01": "IA", "REF02": "3286495"}),
        Segment(
            "TD5",
            {
                "TD501": "Z",
                "TD502": "ZZ",
                "TD503": "UPS",
                "TD504": "ZZ",
                "TD505": "Ground",
            },
        ),
    ]
    if packing_language:
        nodes.insert(2, Segment("REF", {"REF01": "PK", "REF03": packing_language}))
    if ship_to:
        nodes.append(
            Loop(
                "N1_LOOP",
                [
                    Segment(
                        "N1",
                        {
                            "N101": "ST",
                            "N102": ship_to_name,
                            "N103": "ZZ",
                            "N104": "0001",
                        },
                    ),
                    Segment(
                        "N3", {"N301": street, **({"N302": street2} if street2 else {})}
                    ),
                    Segment(
                        "N4",
                        {
                            "N401": "ANYTOWN",
                            "N402": ship_to_state,
                            "N403": "99501",
                            "N404": ship_to_country,
                        },
                    ),
                    *_contact(phone, email),
                ],
            )
        )
    nodes.append(
        Loop(
            "PO1_LOOP",
            [
                Segment(
                    "PO1",
                    {
                        "PO101": "0001",
                        "PO102": quantity,
                        "PO103": "EA",
                        "PO104": "5.5",
                        "PO106": "SK",
                        "PO107": "COSTCO-1",
                        "PO108": "VN",
                        "PO109": vendor_sku,
                    },
                )
            ],
        )
    )
    nodes.append(Segment("CTT", {"CTT01": "1"}))
    envelope = outbound.Envelope(
        sender_id=SENDER,
        receiver_id="OURID",
        control_number=7,
        production=False,
        sent_at=datetime(2020, 3, 10, 9, 0),
        interchange_version="00401",
        functional_version="004010",
        functional_id="PO",
    )
    return outbound.render(
        outbound.interchange(envelope, Loop("BODY", nodes), "850", "0001"), MAP_PATH
    )


class TestFlow850(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.mapping = cls.env["edi.rithum.costco.mapping.850"]
        cls.backend = cls.env.ref("edi_rithum.rithum_backend")
        cls.backend.x12_timezone = "America/Toronto"
        scheme = cls.env.ref("edi_x12.id_category_x12")
        cls.partner = cls.env["res.partner"].create({"name": "Retail Customer"})
        cls.env["res.partner.id_number"].create(
            {"partner_id": cls.partner.id, "category_id": scheme.id, "name": SENDER}
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Widget", "default_code": "999999"}
        )
        cls.unit = cls.env.ref("uom.product_uom_unit")
        cls.unit.unece_code = "C62"

    def _create_orders(self, *args, **kwargs):
        return self.mapping.create_orders(*args, backend=self.backend, **kwargs)

    def _confirm_from_costco(self, order):
        """Confirm ``order`` as the intake does an order received from Costco."""
        order.origin_exchange_record_id = self.backend.create_record(
            "rithum_in",
            {
                "rithum_partner_id": self.env.ref(
                    "edi_rithum_costco.rithum_partner_costco"
                ).id
            },
        )
        order.action_confirm()

    def test_order_is_created_with_lines_and_ship_to(self):
        (order,) = self._create_orders(_order_text(), SCHEME, MAP_PATH)
        self.assertEqual(order.partner_id, self.partner)
        self.assertEqual(order.client_order_ref, "PO-7741")
        (line,) = order.order_line
        self.assertEqual(line.product_id, self.product)
        self.assertEqual(line.product_uom_id, self.unit)
        self.assertEqual(line.product_uom_qty, 2)
        self.assertEqual(line.price_unit, 5.5)
        self.assertEqual(line.edi_id, "0001")
        self.assertEqual(line.costco_sku, "COSTCO-1")
        self.assertEqual(order.costco_shipping_method, "Ground")

    def test_the_order_is_dated_from_midnight_in_the_backend_time_zone(self):
        """BEG05 is Costco's day: midnight UTC would show the evening before."""
        (order,) = self._create_orders(
            _order_text(po_number="PO-DATE"), SCHEME, MAP_PATH
        )
        # 2020-03-10 00:00 in Toronto (daylight time, UTC-4), stored in UTC.
        self.assertEqual(order.date_order, datetime(2020, 3, 10, 4, 0))
        self._confirm_from_costco(order)
        self.assertEqual(
            order.date_order,
            datetime(2020, 3, 10, 4, 0),
            "confirming the order must not date it from today",
        )

    def test_ship_to_becomes_a_delivery_contact_of_the_customer(self):
        (order,) = self._create_orders(
            _order_text(po_number="PO-SHIP"), SCHEME, MAP_PATH
        )
        shipping = order.partner_shipping_id
        self.assertEqual(shipping.parent_id, self.partner)
        self.assertEqual(shipping.type, "delivery")
        self.assertEqual(
            (shipping.street, shipping.zip, shipping.country_id.code),
            ("1 MAIN ST", "99501", "US"),
        )

    def test_order_without_ship_to_is_accepted(self):
        # The heading N1 loop is M/U (Costco's requirement), not X12 M, so the map
        # accepts a PO without it. The order then ships to the customer's address.
        orders = self._create_orders(
            _order_text(po_number="PO-NOSHIP", ship_to=False), SCHEME, MAP_PATH
        )
        self.assertEqual(orders.partner_shipping_id, orders.partner_id)

    def test_same_po_twice_is_refused(self):
        self._create_orders(_order_text(po_number="PO-DUP"), SCHEME, MAP_PATH)
        with self.assertRaises(UserError):
            self._create_orders(_order_text(po_number="PO-DUP"), SCHEME, MAP_PATH)

    def test_a_po_number_reused_after_the_window_is_a_new_order(self):
        """Costco recycles the numbers of old orders."""
        (old,) = self._create_orders(
            _order_text(po_number="PO-REUSED"), SCHEME, MAP_PATH
        )
        old.date_order = datetime(2019, 12, 10, 5, 0)  # 91 days before 2020-03-10
        (new,) = self._create_orders(
            _order_text(po_number="PO-REUSED"), SCHEME, MAP_PATH
        )
        self.assertNotEqual(new, old)

    def test_the_window_counts_whole_days_in_the_backend_time_zone(self):
        """90 days before 2020-03-10 is 2019-12-11: that day is still inside."""
        (old,) = self._create_orders(_order_text(po_number="PO-EDGE"), SCHEME, MAP_PATH)
        old.date_order = datetime(2019, 12, 11, 5, 0)  # midnight in Toronto
        with self.assertRaises(UserError):
            self._create_orders(_order_text(po_number="PO-EDGE"), SCHEME, MAP_PATH)

    def test_the_window_is_set_on_the_backend(self):
        (old,) = self._create_orders(
            _order_text(po_number="PO-SHORT"), SCHEME, MAP_PATH
        )
        old.date_order = datetime(2020, 3, 1, 5, 0)
        self.backend.costco_duplicate_po_days = 7
        (new,) = self._create_orders(
            _order_text(po_number="PO-SHORT"), SCHEME, MAP_PATH
        )
        self.assertNotEqual(new, old)

    def test_an_order_cannot_be_dated_without_a_time_zone(self):
        self.backend.x12_timezone = False
        with self.assertRaisesRegex(UserError, "time zone"):
            self._create_orders(_order_text(po_number="PO-NOTZ"), SCHEME, MAP_PATH)

    def test_both_lines_of_the_street_are_kept_in_the_order_they_were_sent(self):
        # Costco puts "care of" or the apartment first and the street second.
        (order,) = self._create_orders(
            _order_text(
                po_number="PO-2LINES",
                street="Care of Jane Sample",
                street2="4 Kingsway",
            ),
            SCHEME,
            MAP_PATH,
        )
        shipping = order.partner_shipping_id
        self.assertEqual(shipping.street, "Care of Jane Sample")
        self.assertEqual(shipping.street2, "4 Kingsway")

    def test_the_same_ship_to_twice_reuses_the_contact(self):
        first = self._create_orders(
            _order_text(po_number="PO-A", street2="Unit 2"), SCHEME, MAP_PATH
        )
        second = self._create_orders(
            _order_text(po_number="PO-B", street2="Unit 2"), SCHEME, MAP_PATH
        )
        self.assertEqual(first.partner_shipping_id, second.partner_shipping_id)

    def test_an_address_that_differs_only_by_street2_is_another_contact(self):
        first = self._create_orders(
            _order_text(po_number="PO-U1", street2="Unit 1"), SCHEME, MAP_PATH
        )
        second = self._create_orders(
            _order_text(po_number="PO-U2", street2="Unit 2"), SCHEME, MAP_PATH
        )
        self.assertNotEqual(first.partner_shipping_id, second.partner_shipping_id)

    def test_an_address_without_street2_does_not_take_a_contact_with_one(self):
        """A former apartment number must not stay on the label."""
        with_unit = self._create_orders(
            _order_text(po_number="PO-S1", street2="Apt 4"), SCHEME, MAP_PATH
        )
        without = self._create_orders(_order_text(po_number="PO-S2"), SCHEME, MAP_PATH)
        self.assertNotEqual(with_unit.partner_shipping_id, without.partner_shipping_id)
        self.assertFalse(without.partner_shipping_id.street2)
        again = self._create_orders(_order_text(po_number="PO-S3"), SCHEME, MAP_PATH)
        self.assertEqual(again.partner_shipping_id, without.partner_shipping_id)

    def test_a_po_number_can_come_again_once_its_order_is_cancelled(self):
        (order,) = self._create_orders(
            _order_text(po_number="PO-AGAIN"), SCHEME, MAP_PATH
        )
        order._action_cancel()
        (again,) = self._create_orders(
            _order_text(po_number="PO-AGAIN"), SCHEME, MAP_PATH
        )
        self.assertNotEqual(again, order)

    def test_a_resent_po_is_refused_even_once_delivered(self):
        """A resent 850 keeps its date: it must not ship a second time."""
        (order,) = self._create_orders(
            _order_text(po_number="PO-CLOSED"), SCHEME, MAP_PATH
        )
        self._confirm_from_costco(order)
        picking = order.picking_ids
        picking.move_ids.quantity = picking.move_ids.product_uom_qty
        picking.move_ids.picked = True
        picking.with_context(skip_immediate=True, skip_backorder=True).button_validate()
        self.assertEqual(order.delivery_status, "full")
        with self.assertRaisesRegex(UserError, "PO-CLOSED already exists"):
            self._create_orders(_order_text(po_number="PO-CLOSED"), SCHEME, MAP_PATH)

    def test_a_po_number_still_open_is_a_duplicate(self):
        (order,) = self._create_orders(
            _order_text(po_number="PO-OPEN"), SCHEME, MAP_PATH
        )
        self._confirm_from_costco(order)
        with self.assertRaisesRegex(UserError, "PO-OPEN already exists"):
            self._create_orders(_order_text(po_number="PO-OPEN"), SCHEME, MAP_PATH)

    def test_a_stranger_at_the_same_address_is_never_the_delivery_contact(self):
        stranger = self.env["res.partner"].create(
            {
                "name": "Someone Else",
                "type": "delivery",
                "street": "1 MAIN ST",
                "city": "ANYTOWN",
                "zip": "99501",
                "country_id": self.env.ref("base.us").id,
            }
        )
        (order,) = self._create_orders(
            _order_text(po_number="PO-STRANGER"), SCHEME, MAP_PATH
        )
        shipping = order.partner_shipping_id
        self.assertNotEqual(shipping, stranger)
        self.assertEqual((shipping.name, shipping.parent_id), ("SHIP TO", self.partner))

    def test_another_recipient_at_the_same_address_is_another_contact(self):
        first = self._create_orders(
            _order_text(po_number="PO-R1", ship_to_name="ANNE"), SCHEME, MAP_PATH
        )
        second = self._create_orders(
            _order_text(po_number="PO-R2", ship_to_name="BOB"), SCHEME, MAP_PATH
        )
        self.assertNotEqual(first.partner_shipping_id, second.partner_shipping_id)

    def test_the_recipients_phone_and_email_go_on_the_delivery_contact(self):
        (order,) = self._create_orders(
            _order_text(
                po_number="PO-PHONE", phone="555-555-5555", email="jane@sample.com"
            ),
            SCHEME,
            MAP_PATH,
        )
        shipping = order.partner_shipping_id
        self.assertEqual(
            (shipping.phone, shipping.email), ("555-555-5555", "jane@sample.com")
        )

    def test_a_recipient_with_only_a_phone_has_no_email(self):
        (order,) = self._create_orders(
            _order_text(po_number="PO-ONLYPHONE", phone="555-555-1111"),
            SCHEME,
            MAP_PATH,
        )
        shipping = order.partner_shipping_id
        self.assertEqual((shipping.phone, shipping.email), ("555-555-1111", False))

    def test_a_new_number_updates_the_recipients_contact(self):
        first = self._create_orders(
            _order_text(po_number="PO-N1", phone="555-555-1111"), SCHEME, MAP_PATH
        )
        second = self._create_orders(
            _order_text(
                po_number="PO-N2", phone="555-555-2222", email="new@sample.com"
            ),
            SCHEME,
            MAP_PATH,
        )
        self.assertEqual(first.partner_shipping_id, second.partner_shipping_id)
        contact = second.partner_shipping_id
        self.assertEqual(
            (contact.phone, contact.email), ("555-555-2222", "new@sample.com")
        )

    def test_an_order_without_contact_details_keeps_those_already_known(self):
        first = self._create_orders(
            _order_text(
                po_number="PO-K1", phone="555-555-1111", email="keep@sample.com"
            ),
            SCHEME,
            MAP_PATH,
        )
        second = self._create_orders(_order_text(po_number="PO-K2"), SCHEME, MAP_PATH)
        contact = second.partner_shipping_id
        self.assertEqual(contact, first.partner_shipping_id)
        self.assertEqual(
            (contact.phone, contact.email), ("555-555-1111", "keep@sample.com")
        )

    def test_unknown_product_is_refused(self):
        with self.assertRaises(UserError):
            self._create_orders(
                _order_text(po_number="PO-SKU", vendor_sku="000000"), SCHEME, MAP_PATH
            )

    def test_line_without_vendor_item_number_is_refused(self):
        # PO109 is required in the packing slip, so a line without it is not matched.
        text = _order_text(po_number="PO-NOVN").replace("*VN*999999", "")
        with self.assertRaises(UserError):
            self._create_orders(text, SCHEME, MAP_PATH)

    def test_unknown_sender_is_refused(self):
        with self.assertRaises(UserError):
            self._create_orders(_order_text(po_number="PO-SENDER"), "OTHER", MAP_PATH)

    def test_invalid_document_is_refused(self):
        with self.assertRaises(UserError):
            self._create_orders("ISA*garbage~", SCHEME, MAP_PATH)

    def _shipping(self, **kwargs):
        text = _order_text(**kwargs)
        return self._create_orders(text, SCHEME, MAP_PATH).partner_shipping_id

    def test_the_contact_gets_the_packing_slip_language(self):
        self.env["res.lang"]._activate_lang("fr_CA")
        shipping = self._shipping(po_number="PO-FR", packing_language="FR")
        self.assertEqual(shipping.lang, "fr_CA")

    def test_english_falls_back_to_an_installed_english_language(self):
        shipping = self._shipping(po_number="PO-EN", packing_language="EN")
        self.assertTrue(shipping.lang.startswith("en_"))

    def test_no_language_in_the_file_leaves_the_contact_language_empty(self):
        shipping = self._shipping(po_number="PO-NOLANG")
        self.assertFalse(shipping.lang)

    def test_a_language_that_is_not_installed_is_reported_not_guessed(self):
        self.env["res.lang"].search([("code", "like", "fr_")]).active = False
        shipping = self._shipping(po_number="PO-NOFR", packing_language="FR")
        self.assertFalse(shipping.lang)
        order = self.env["sale.order"].search([("client_order_ref", "=", "PO-NOFR")])
        self.assertIn(
            "no installed language", " ".join(order.message_ids.mapped("body"))
        )

    def test_a_ship_to_without_country_takes_the_customers(self):
        canada = self.env.ref("base.ca")
        self.partner.country_id = canada
        shipping = self._shipping(
            po_number="PO-CA", ship_to_country="", ship_to_state="QC"
        )
        self.assertEqual(shipping.country_id, canada)
        self.assertEqual(shipping.state_id.code, "QC")

    def test_a_ship_to_without_country_stays_without_one_if_the_customer_has_none(
        self,
    ):
        shipping = self._shipping(po_number="PO-NOCTRY", ship_to_country="")
        self.assertFalse(shipping.country_id)
        self.assertFalse(shipping.state_id)

    def test_the_new_fields_are_on_the_sale_order_form(self):
        arch = self.env["sale.order"].get_view(view_type="form")["arch"]
        self.assertIn('name="costco_shipping_method"', arch)
        self.assertIn('name="costco_sku"', arch)

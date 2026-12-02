from .test_booking import TestBookingCommon

ZPL_1 = b"^XA^FDPackage 1^FS^XZ\n"
ZPL_2 = b"^XA^FDPackage 2^FS^XZ\n"


class TestNativeLabel(TestBookingCommon):
    """Odoo's carriers post their labels in the chatter and set no label field."""

    def setUp(self):
        super().setUp()
        self.posted = []  # (name, content) the carrier posts on each booking

    def _send_shipping(self, carrier, pickings):
        if not self.posted:
            return super()._send_shipping(carrier, pickings)
        for picking in pickings:
            picking.message_post(body="Shipment created", attachments=self.posted)
        return [
            {"exact_price": 0.0, "tracking_number": f"TRK-{p.id}"} for p in pickings
        ]

    def test_single_label(self):
        picking = self.make_booked_picking()
        self.posted = [("LabelCARRIER.pdf", self.pdf)]
        picking.action_book_shipment()
        self.assertEqual(picking.shipping_label_attachment_id.name, "LabelCARRIER.pdf")

    def test_pdf_labels_merged(self):
        picking = self.make_booked_picking(n_packages=2)
        self.posted = [
            ("LabelCARRIER-1.pdf", self.pdf),
            ("LabelCARRIER-2.pdf", self.pdf),
        ]
        picking.action_book_shipment()
        label = picking.shipping_label_attachment_id
        self.assertEqual(label.mimetype, "application/pdf")
        self.assertTrue(label.name.startswith("Label-"))
        self.assertTrue(label.raw.startswith(b"%PDF"))
        self.assertGreater(len(label.raw), len(self.pdf))

    def test_zpl_labels_joined(self):
        picking = self.make_booked_picking(n_packages=2)
        self.posted = [("LabelCARRIER-1.ZPL", ZPL_1), ("LabelCARRIER-2.ZPL", ZPL_2)]
        picking.action_book_shipment()
        self.assertEqual(picking.shipping_label_attachment_id.raw, ZPL_1 + ZPL_2)

    def test_other_documents_ignored(self):
        """Customs documents and return labels are not the label that prints."""
        picking = self.make_booked_picking()
        self.posted = [
            ("LabelCARRIER.pdf", self.pdf),
            ("CommercialInvoice.pdf", self.pdf),
            ("ReturnLabelCARRIER.pdf", self.pdf),
        ]
        picking.action_book_shipment()
        self.assertEqual(picking.shipping_label_attachment_id.name, "LabelCARRIER.pdf")

    def test_mixed_formats_keep_first(self):
        picking = self.make_booked_picking(n_packages=2)
        self.posted = [("LabelCARRIER-1.pdf", self.pdf), ("LabelCARRIER-2.ZPL", ZPL_2)]
        picking.action_book_shipment()
        self.assertEqual(
            picking.shipping_label_attachment_id.name, "LabelCARRIER-1.pdf"
        )
        self.assertIn("different formats", picking.message_ids[0].body)

    def test_carrier_label_kept(self):
        """A carrier that sets the label itself keeps its own."""
        picking = self.make_booked_picking()
        picking.action_book_shipment()
        self.assertEqual(
            picking.shipping_label_attachment_id.name, f"LabelTEST-{picking.name}.pdf"
        )

    def test_rebooking_prints_new_label_only(self):
        picking = self.make_booked_picking()
        self.posted = [("LabelOLD.pdf", self.pdf)]
        picking.action_book_shipment()

        picking.cancel_shipment()
        self.assertFalse(picking.shipping_label_attachment_id)

        self.posted = [("LabelNEW.pdf", self.pdf)]
        picking.action_book_shipment()
        self.assertEqual(picking.shipping_label_attachment_id.name, "LabelNEW.pdf")

    def test_native_flow_label_at_validation(self):
        """Booked at validation, the label is kept and prints then."""
        self.carrier.book_before_validation = False
        picking = self.make_booked_picking()
        self.posted = [("LabelCARRIER.pdf", self.pdf)]
        result = picking.button_validate()
        self.assertEqual(picking.shipping_label_attachment_id.name, "LabelCARRIER.pdf")
        self.assertEqual(result["tag"], "do_multi_print")

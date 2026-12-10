import logging

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import html2plaintext, pdf

from odoo.addons.base.models.ir_attachment import IrAttachment
from odoo.addons.stock.models.stock_package import StockPackage
from odoo.addons.web.controllers.utils import clean_action

from ..tools.tools import records_changing

_logger = logging.getLogger(__name__)

# button_validate books the shipment instead of validating: see action_book_shipment
BOOKING_CONTEXT = "delivery_booking"
# Lifts the lock of booked deliveries: set while validating them
UNLOCK_CONTEXT = "delivery_booking_unlocked"
# What was sent to the carrier: a booked delivery cannot change them
LOCKED_PICKING_FIELDS = frozenset(
    {
        "partner_id",
        "carrier_id",
        "picking_type_id",
        "location_id",
        "location_dest_id",
        "shipping_reference",
    }
)


class StockPicking(models.Model):
    _inherit = "stock.picking"

    tracking_email_sent = fields.Boolean(copy=False)
    shipping_reference = fields.Char(
        copy=False,
        tracking=True,
        help="Reference printed on the shipping label, such as the customer's "
        "purchase order number. Carriers that support it send it with the shipment.",
    )
    shipping_label_attachment_id = fields.Many2one("ir.attachment", copy=False)
    shipping_label_pdf_id = fields.Many2one("ir.attachment", copy=False)
    shipping_label_zpl_id = fields.Many2one("ir.attachment", copy=False)

    delivery_instructions = fields.Char(
        compute="_compute_delivery_instructions",
        store=True,
    )

    ready_to_ship = fields.Boolean(copy=False, compute="_compute_ready_to_ship")

    shipment_booked_date = fields.Datetime(
        copy=False,
        readonly=True,
        help="When the shipment was booked with the carrier, ahead of validation.",
    )
    autoprint_done = fields.Boolean(
        copy=False,
        help="The documents of the operation type were printed automatically.",
    )
    booked_address = fields.Char(
        copy=False,
        readonly=True,
        help="The delivery address the shipment was booked to.",
    )
    can_book_shipment = fields.Boolean(compute="_compute_can_book_shipment")
    booking_locked = fields.Boolean(
        compute="_compute_booking_locked",
        help="Booked with the carrier and not validated yet: nothing that was sent "
        "to the carrier can change until the shipment is cancelled.",
    )

    @api.depends("sale_id", "sale_id.note", "sale_id.delivery_message")
    def _compute_delivery_instructions(self) -> None:
        for picking in self:
            note = ""
            if picking.sale_id:
                if picking.sale_id.note:
                    text = html2plaintext(picking.sale_id.note)
                    # prevent default T&C from showing up
                    if (
                        picking.env.company.terms_type and "http" in text
                    ) or text == picking.env.company.invoice_terms:
                        pass
                    else:
                        note = text
                elif picking.sale_id.delivery_message:
                    note = picking.sale_id.delivery_message
            picking.delivery_instructions = note

    @api.depends("move_line_ids", "move_line_ids.picked")
    def _compute_ready_to_ship(self):
        for record in self:
            record.ready_to_ship = all(record.move_line_ids.mapped("picked"))

    def _get_autoprint_report_actions(self) -> list[dict]:
        """Extends stock.picking._get_autoprint_report_actions.

        Documents print once per delivery: one booked before validation printed
        them when it was booked, and prints nothing more when it is validated.
        While booking, only the deliveries actually booked print.
        """
        pickings = self.filtered(lambda p: not p.autoprint_done)
        if self.env.context.get(BOOKING_CONTEXT):
            pickings = pickings.filtered("shipment_booked_date")
        pickings.autoprint_done = True
        return pickings._get_autoprint_report_actions_once()

    def _get_autoprint_report_actions_once(self) -> list[dict]:
        report_actions: list[dict] = super()._get_autoprint_report_actions()
        pickings_print_delivery_label = self.filtered(
            lambda p: (
                p.picking_type_id.auto_print_delivery_label
                and p.shipping_label_attachment_id
            )
        )
        pdf_pickings = pickings_print_delivery_label.filtered(
            lambda p: p.shipping_label_attachment_id.mimetype == "application/pdf"
        )
        zpl_pickings = pickings_print_delivery_label - pdf_pickings
        pickings_print_instructions_label = self.filtered(
            lambda p: (
                p.picking_type_id.auto_print_instructions_label
                and p.delivery_instructions
            )
        )
        if zpl_pickings:
            action = self.env.ref(
                "delivery_common.report_shipping_label"
            ).report_action(zpl_pickings.ids, config=False)
            clean_action(action, self.env)
            report_actions.append(action)

        if pdf_pickings:
            action = self.env.ref(
                "delivery_common.report_shipping_label_pdf"
            ).report_action(pdf_pickings.ids, config=False)
            clean_action(action, self.env)
            report_actions.append(action)

        if pickings_print_instructions_label:
            action = self.env.ref(
                "delivery_common.action_report_delivery_instructions_label"
            ).report_action(pickings_print_instructions_label.ids, config=False)
            clean_action(action, self.env)
            report_actions.append(action)

        return report_actions

    def action_print_shipping_label(self):
        self.ensure_one()
        attachment = self.shipping_label_attachment_id
        if not attachment:
            raise UserError(
                self.env._("No shipping label is available for this picking.")
            )
        report_ref = (
            "delivery_common.report_shipping_label_pdf"
            if attachment.mimetype == "application/pdf"
            else "delivery_common.report_shipping_label"
        )
        return self.env.ref(report_ref).report_action(self.ids, config=False)

    def _send_confirmation_email(self):
        res = super()._send_confirmation_email()
        for record in self:
            if (
                not record.tracking_email_sent
                and record.carrier_id
                and record.carrier_id.send_confirmation_email
                and record.carrier_id.confirmation_template_id
            ):
                subtype_id = self.env.ref("mail.mt_comment").id
                record.tracking_email_sent = True
                delivery_template = record.carrier_id.confirmation_template_id
                record.with_context(force_send=True).message_post_with_source(
                    delivery_template,
                    email_layout_xmlid="mail.mail_notification_light",
                    subtype_id=subtype_id,
                )

        return res

    def _get_packages(self) -> StockPackage:
        domain = Domain("picking_ids", "in", self.ids)
        if self.state != "done":
            packages = self.env["stock.package"].search(domain)
            return packages
        else:
            package_histories = self.env["stock.package.history"].search(domain)
            packages = package_histories.mapped("package_id")
            return packages

    def delete_labels(self):
        self.ensure_one()
        attachments = (
            self.shipping_label_pdf_id
            | self.shipping_label_zpl_id
            | self.shipping_label_attachment_id
        )
        attachments.unlink()
        self.write(
            {
                "shipping_label_pdf_id": False,
                "shipping_label_zpl_id": False,
                "shipping_label_attachment_id": False,
            }
        )

    # Booking before validation
    #
    # With a carrier set to book before validation, the shipment is booked once
    # the delivery is packed, and the delivery is validated when the carrier
    # picks it up. Booking goes through button_validate, so it passes every
    # check and wizard a validation does, and stops where the stock would move.

    @api.depends(
        "state",
        "picking_type_code",
        "carrier_id.book_before_validation",
        "carrier_tracking_ref",
        "shipment_booked_date",
    )
    def _compute_can_book_shipment(self) -> None:
        for picking in self:
            picking.can_book_shipment = (
                picking.state == "assigned"
                and picking._requires_booking()
                and not picking.shipment_booked_date
                and not picking.carrier_tracking_ref
            )

    @api.depends("state", "shipment_booked_date")
    def _compute_booking_locked(self) -> None:
        for picking in self:
            picking.booking_locked = bool(
                picking.shipment_booked_date and picking.state not in ("done", "cancel")
            )

    def _requires_booking(self) -> bool:
        """A delivery whose carrier books before validation."""
        self.ensure_one()
        return bool(
            self.picking_type_code == "outgoing"
            and self.carrier_id.book_before_validation
        )

    def action_book_shipment(self) -> dict | bool:
        """Book the shipment of each delivery with its carrier.

        Runs ``button_validate`` with the booking context: every check and wizard
        of a validation applies, ``_action_done`` books instead of moving the
        stock, and the documents of the operation type print.
        """
        if not self:
            raise UserError(self.env._("Select the deliveries to book."))
        not_bookable = self.filtered(lambda p: not p.can_book_shipment)
        if not_bookable:
            raise UserError(
                self.env._(
                    "These deliveries cannot be booked: %(names)s. A delivery can be "
                    "booked when it is ready, not booked yet, and its delivery "
                    "method books before validation.",
                    names=", ".join(not_bookable.mapped("name")),
                )
            )
        self._check_ships_everything(require_picked=False)
        result = self.with_context(**{BOOKING_CONTEXT: True}).button_validate()
        if result is True:
            return self._booking_notification()
        return result

    def _booking_notification(self) -> dict:
        booked = self.filtered("shipment_booked_date")
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Shipment booking"),
                "message": self.env._(
                    "%(booked)s of %(total)s deliveries booked.",
                    booked=len(booked),
                    total=len(self),
                ),
                "type": "success" if booked == self else "warning",
                "sticky": booked != self,
            },
        }

    def _check_ships_everything(self, require_picked: bool) -> None:
        """Refuse to book a delivery that would leave units behind.

        A booked delivery must hold what is in its boxes and nothing else, so no
        backorder is made while booking. ``require_picked`` also refuses moves that
        are not picked: validation leaves those behind as well.
        """
        for picking in self:
            short = picking.move_ids.filtered(
                lambda move: move.state not in ("done", "cancel")
                and (
                    move.product_uom.compare(move.quantity, move.product_uom_qty) < 0
                    or (require_picked and not move.picked)
                )
            )
            if short:
                raise UserError(
                    self.env._(
                        "The delivery %(name)s does not send everything it should "
                        "(%(products)s). A booked delivery cannot leave a backorder: "
                        "pick the full quantities, or change the demand, then book.",
                        name=picking.name,
                        products=", ".join(short.product_id.mapped("display_name")),
                    )
                )

    def button_validate(self):
        """Extends stock.picking.button_validate.

        A delivery whose carrier books before validation must be booked first, to
        the address it still has. Validating lifts the lock of booked deliveries.
        """
        if self.env.context.get(BOOKING_CONTEXT):
            return super().button_validate()
        self._check_booked_before_validation()
        self._check_booked_address_unchanged()
        unlocked = self.with_context(**{UNLOCK_CONTEXT: True})
        return super(StockPicking, unlocked).button_validate()

    def _check_booked_before_validation(self) -> None:
        unbooked = self.filtered(
            lambda p: p.state not in ("done", "cancel")
            and p._requires_booking()
            and not p.shipment_booked_date
        )
        if unbooked:
            raise UserError(
                self.env._(
                    "Book the shipment of these deliveries before validating them: "
                    "%(names)s. Their delivery method books before validation, and "
                    "they are validated when the carrier picks them up.",
                    names=", ".join(unbooked.mapped("name")),
                )
            )

    def _check_booked_address_unchanged(self) -> None:
        moved = self.filtered(
            lambda p: p.booking_locked and p.booked_address != p._booking_address()
        )
        if moved:
            raise UserError(
                self.env._(
                    "The delivery address of %(names)s changed after the shipment was "
                    "booked: cancel the shipment and book it again.",
                    names=", ".join(moved.mapped("name")),
                )
            )

    def _booking_address(self) -> str:
        """The parts of the delivery address a carrier puts on the label."""
        self.ensure_one()
        partner = self.partner_id
        return "|".join(
            part or ""
            for part in (
                partner.name,
                partner.street,
                partner.street2,
                partner.city,
                partner.zip,
                partner.state_id.code,
                partner.country_id.code,
            )
        )

    def _action_done(self) -> bool:
        """Extends stock.picking._action_done: book instead, while booking.

        Every check of ``button_validate`` and of the overrides above this one has
        passed. Nothing moves: the delivery stays ready until the carrier picks it
        up, and is validated then.
        """
        if not self.env.context.get(BOOKING_CONTEXT):
            return super()._action_done()
        self._check_company()
        self._check_ships_everything(require_picked=True)
        self._book_shipments()
        return True

    def _book_shipments(self) -> None:
        """Book each delivery with its carrier.

        A shipment the carrier booked cannot be undone by a rollback here. If the
        first booking fails, nothing was booked and the error is raised. After
        that, a failure is posted on its delivery with an activity, and the others
        go on.
        """
        booked = self.browse()
        for picking in self:
            try:
                with self.env.cr.savepoint():
                    picking._book_shipment()
            except UserError as error:
                if not booked:
                    raise
                picking._notify_booking_failure(str(error))
                continue
            booked |= picking

    def _book_shipment(self) -> None:
        """Send the delivery to its carrier, and mark it booked.

        ``picking_id`` in the context makes the weight of a package come from the
        move lines of this delivery: before validation, its quants are not in it.
        """
        self.ensure_one()
        self._check_carrier_details_compliance()
        self.with_context(picking_id=self.id).send_to_shipper()
        self.write(
            {
                "shipment_booked_date": fields.Datetime.now(),
                "booked_address": self._booking_address(),
            }
        )

    def _notify_booking_failure(self, message: str) -> None:
        self.ensure_one()
        self.message_post(body=message, message_type="notification")
        self.sudo().activity_schedule(
            "mail.mail_activity_data_warning",
            fields.Date.today(),
            note=self._carrier_exception_note(message),
            user_id=self.user_id.id or self.env.uid,
        )

    def cancel_shipment(self) -> None:
        """Extends stock.picking.cancel_shipment: the delivery is no longer booked.

        Its label no longer prints: the attachments stay in the chatter as
        history. Its documents print again when it is booked again.
        """
        result = super().cancel_shipment()
        self.write(
            {
                "shipment_booked_date": False,
                "booked_address": False,
                "autoprint_done": False,
                "shipping_label_attachment_id": False,
                "shipping_label_pdf_id": False,
                "shipping_label_zpl_id": False,
            }
        )
        return result

    # The label of native carriers

    def send_to_shipper(self) -> None:
        """Extends stock.picking.send_to_shipper: keep the label it created.

        The carriers of this repository set ``shipping_label_attachment_id``
        themselves. Odoo's carriers only post their labels in the chatter, as
        attachments named "Label...": the ones this booking added become the label
        that prints. Return labels and customs documents are named otherwise.
        """
        self.ensure_one()
        before = self._shipping_label_candidates()
        result = super().send_to_shipper()
        if not self.shipping_label_attachment_id:
            labels = self._shipping_label_candidates() - before
            if labels:
                self.shipping_label_attachment_id = self._combine_shipping_labels(
                    labels
                )
        return result

    def _shipping_label_candidates(self) -> IrAttachment:
        return self.env["ir.attachment"].search(
            [
                ("res_model", "=", "stock.picking"),
                ("res_id", "=", self.id),
                ("name", "=ilike", "label%"),
            ],
            order="id",
        )

    def _combine_shipping_labels(self, labels: IrAttachment) -> IrAttachment:
        """One attachment holding the labels of every package.

        PDF labels are merged in one document, ZPL labels are put one after the
        other. A mix of both cannot print as one: the first one is kept and the
        delivery says so.
        """
        self.ensure_one()
        if len(labels) == 1:
            return labels
        pdf_labels = labels.filtered(lambda a: a.mimetype == "application/pdf")
        if pdf_labels == labels:
            content = pdf.merge_pdf(labels.mapped("raw"))
            extension, mimetype = "pdf", "application/pdf"
        elif not pdf_labels:
            content = b"\n".join(label.raw.strip() for label in labels) + b"\n"
            extension, mimetype = "zpl", "text/plain"
        else:
            self.message_post(
                body=self.env._(
                    "The carrier returned labels of different formats: only %(name)s "
                    "prints. Print the others from the chatter.",
                    name=labels[0].name,
                ),
                message_type="notification",
            )
            return labels[0]
        return self.env["ir.attachment"].create(
            {
                "name": f"Label-{self.name}.{extension}".replace("/", "_"),
                "raw": content,
                "mimetype": mimetype,
                "res_model": "stock.picking",
                "res_id": self.id,
            }
        )

    # The lock of booked deliveries

    def _check_booking_lock(self) -> None:
        """Refuse to change a booked delivery: the carrier has the booked one."""
        if self.env.context.get(UNLOCK_CONTEXT):
            return
        locked = self.filtered("booking_locked")
        if locked:
            raise UserError(
                self.env._(
                    "%(names)s: the shipment is booked with the carrier "
                    "(%(tracking)s), so the delivery cannot change. Cancel the "
                    "shipment first, then book it again.",
                    names=", ".join(locked.mapped("name")),
                    tracking=", ".join(
                        ref for ref in locked.mapped("carrier_tracking_ref") if ref
                    ),
                )
            )

    def write(self, vals: dict) -> bool:
        """Extends stock.picking.write: a booked delivery keeps what was booked."""
        records_changing(self, vals, LOCKED_PICKING_FIELDS)._check_booking_lock()
        return super().write(vals)

    def action_cancel(self) -> bool:
        """Extends stock.picking.action_cancel: not while booked."""
        self._check_booking_lock()
        return super().action_cancel()

    def do_unreserve(self) -> None:
        """Extends stock.picking.do_unreserve: not while booked."""
        self._check_booking_lock()
        return super().do_unreserve()

    def action_split_transfer(self):
        """Extends stock.picking.action_split_transfer: not while booked."""
        self._check_booking_lock()
        return super().action_split_transfer()

    def action_put_in_pack(self, **kwargs):
        """Extends stock.picking.action_put_in_pack: not while booked."""
        self._check_booking_lock()
        return super().action_put_in_pack(**kwargs)

"""Send the carrier's shipper contact (delivery_common) as the UPS shipper.

delivery_ups_rest passes the company as the shipper wherever it calls
UPSRequest, a plain class that cannot be inherited through the ORM. Its methods
are wrapped here instead. The wrappers act only for a carrier that has the
``_ups_shipper_contact`` method of this module, so only in the databases where
the module is installed.
"""

import functools
import inspect
from collections.abc import Callable

from odoo.addons.base.models.res_partner import ResPartner
from odoo.addons.delivery_ups_rest.models.ups_request import UPSRequest

# Countries where UPS requires a state, as in UPSRequest._check_required_value
STATE_REQUIRED_COUNTRIES = ("US", "CA", "IE", "VN")


def _shipper_contact(ups: UPSRequest) -> ResPartner | None:
    shipper_contact = getattr(ups.carrier, "_ups_shipper_contact", None)
    return shipper_contact() if shipper_contact else None


def _with_shipper_contact(method: Callable) -> Callable:
    """Wrap a method of UPSRequest so that its ``shipper`` is the shipper contact."""
    signature = inspect.signature(method)

    @functools.wraps(method)
    def wrapper(self: UPSRequest, *args, **kwargs):
        contact = _shipper_contact(self)
        if contact:
            arguments = signature.bind(self, *args, **kwargs)
            arguments.arguments["shipper"] = contact
            return method(*arguments.args, **arguments.kwargs)
        return method(self, *args, **kwargs)

    wrapper._shipper_contact_wrapped = True
    return wrapper


def _check_shipper_contact(ups: UPSRequest, contact: ResPartner) -> str | bool:
    """The error of a shipper contact UPS would refuse, as for the company."""
    missing = [
        label
        for field, label in (
            ("city", ups.carrier.env._("City")),
            ("country_id", ups.carrier.env._("Country")),
            ("phone", ups.carrier.env._("Phone")),
        )
        if not contact[field]
    ]
    if contact.country_id.code in STATE_REQUIRED_COUNTRIES and not contact.state_id:
        missing.append(ups.carrier.env._("State"))
    if not contact.street and not contact.street2:
        missing.append(ups.carrier.env._("Street"))
    if contact.country_id.code != "HK" and not contact.zip:
        missing.append(ups.carrier.env._("ZIP code"))
    if missing:
        return ups.carrier.env._(
            "The shipper contact %(contact)s of the delivery method is missing: "
            "%(fields)s.",
            contact=contact.display_name,
            fields=", ".join(missing),
        )
    if not ups._check_phone_number(contact.phone):
        return ups.carrier.env._(
            "The phone of the shipper contact %(contact)s must be between 1 and 15 "
            "alphanumeric characters.",
            contact=contact.display_name,
        )
    return False


def _with_shipper_contact_check(method: Callable) -> Callable:
    """Wrap UPSRequest._check_required_value to check the shipper contact too."""

    @functools.wraps(method)
    def wrapper(self: UPSRequest, *args, **kwargs):
        error = method(self, *args, **kwargs)
        contact = _shipper_contact(self)
        if error or not contact:
            return error
        return _check_shipper_contact(self, contact)

    wrapper._shipper_contact_wrapped = True
    return wrapper


def _patch_ups_request() -> None:
    for name, wrap in (
        ("_send_shipping", _with_shipper_contact),
        ("_get_shipping_price", _with_shipper_contact),
        ("_check_required_value", _with_shipper_contact_check),
    ):
        method = getattr(UPSRequest, name)
        if not getattr(method, "_shipper_contact_wrapped", False):
            setattr(UPSRequest, name, wrap(method))


_patch_ups_request()

import {useService} from "@web/core/utils/hooks";
import {CalendarCommonPopover} from "@web/views/calendar/calendar_common/calendar_common_popover";

/**
 * Extends web's CalendarCommonPopover: shows the customer reference next to the
 * order number, opens the order (not an edit dialog) and adds a shortcut to the
 * deliveries still to ship.
 */
export class ShippingCalendarPopover extends CalendarCommonPopover {
    static template = "impress_sales_customizations.ShippingCalendarPopover";
    static subTemplates = {
        ...CalendarCommonPopover.subTemplates,
        popover: "impress_sales_customizations.ShippingCalendarPopover.popover",
        footer: "impress_sales_customizations.ShippingCalendarPopover.footer",
    };

    setup() {
        super.setup();
        this.action = useService("action");
        this.orm = useService("orm");
    }

    get rawRecord() {
        return this.props.record.rawRecord;
    }

    /** Order number, followed by the customer reference when there is one. */
    get headerTitle() {
        const {title} = this.props.record;
        const ref = this.rawRecord.client_order_ref;
        return ref ? `${title} - ${ref}` : title;
    }

    get hasOpenDeliveries() {
        return this.rawRecord.open_delivery_count > 0;
    }

    /** @override: the date can only change by dragging the card. */
    get isEventEditable() {
        return false;
    }

    async onOpenDeliveries() {
        const action = await this.orm.call(
            "sale.order",
            "action_view_open_deliveries",
            [[this.rawRecord.id]]
        );
        this.props.close();
        await this.action.doAction(action);
    }
}

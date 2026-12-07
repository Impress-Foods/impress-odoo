import {renderToFragment} from "@web/core/utils/render";
import {CalendarCommonRenderer} from "@web/views/calendar/calendar_common/calendar_common_renderer";
import {convertRecordToEvent} from "@web/views/calendar/utils";
import {ShippingCalendarPopover} from "./shipping_calendar_popover";

/**
 * Orders sit on a day, not a time: week and day scales use FullCalendar's
 * day grid instead of the default time grid, whose hour slots stay empty.
 */
const SCALE_TO_DAY_GRID_VIEW = {
    day: "dayGridDay",
    week: "dayGridWeek",
    month: "dayGridMonth",
};

const LOCKED_DELIVERY_STATUSES = ["full"];

/**
 * Extends web's CalendarCommonRenderer (day, week and month scales) with:
 * - denser order cards (eventTemplate, onEventContent);
 * - shipped orders faded instead of past ones (eventClassNames);
 * - no dragging of shipped or cancelled orders (convertRecordToEvent).
 */
export class ShippingCalendarCommonRenderer extends CalendarCommonRenderer {
    static eventTemplate = "impress_sales_customizations.ShippingCalendarEvent";
    static components = {
        ...CalendarCommonRenderer.components,
        Popover: ShippingCalendarPopover,
    };

    /** @override */
    get options() {
        const {scale, eventLimit} = this.props.model;
        return {
            ...super.options,
            initialView: SCALE_TO_DAY_GRID_VIEW[scale],
            // Show every order of a week or day; only month cells are capped.
            dayMaxEventRows: scale === "month" ? eventLimit : false,
            // The toolbar already shows the week number; in a day grid it
            // would take the first cell's space.
            weekNumbers: scale === "month",
        };
    }

    /**
     * @override
     * Fade shipped orders rather than past ones: an order due today (or late)
     * still needs attention.
     */
    eventClassNames(info) {
        const classes = super
            .eventClassNames(info)
            .filter((className) => className !== "o_past_event");
        const record = this.props.model.records[info.event.id];
        const status = record?.rawRecord.delivery_status;
        if (LOCKED_DELIVERY_STATUSES.includes(status)) {
            classes.push("o_past_event");
        }
        return classes;
    }

    /** @override */
    convertRecordToEvent(record) {
        const event = convertRecordToEvent(record);
        const {state, delivery_status} = record.rawRecord;
        const isLocked = LOCKED_DELIVERY_STATUSES.includes(delivery_status);
        if (state === "cancel" || isLocked) {
            event.editable = false;
        }
        return event;
    }

    /**
     * @override
     * Same as the base method, with the formatted values the card needs.
     */
    onEventContent({event}) {
        const record = this.props.model.records[event.id];
        if (!record) {
            return true;
        }
        const fragment = renderToFragment(this.constructor.eventTemplate, {
            ...record,
            card: this.getCardValues(record),
        });
        return {domNodes: fragment.children};
    }

    getCardValues(record) {
        const raw = record.rawRecord;
        return {
            ref: raw.client_order_ref || "",
            shipTo: raw.partner_shipping_id ? raw.partner_shipping_id[1] : "",
            openDeliveries: raw.open_delivery_count,
            isLate: raw.shipping_is_late,
            isQuotation: raw.state !== "sale",
        };
    }
}

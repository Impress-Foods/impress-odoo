import {registry} from "@web/core/registry";
import {CalendarRenderer} from "@web/views/calendar/calendar_renderer";
import {calendarView} from "@web/views/calendar/calendar_view";
import {ShippingCalendarCommonRenderer} from "./shipping_calendar_common_renderer";

export class ShippingCalendarRenderer extends CalendarRenderer {
    static components = {
        ...CalendarRenderer.components,
        day: ShippingCalendarCommonRenderer,
        week: ShippingCalendarCommonRenderer,
        month: ShippingCalendarCommonRenderer,
    };
}

export const shippingCalendarView = {
    ...calendarView,
    Renderer: ShippingCalendarRenderer,
};

registry.category("views").add("sale_shipping_calendar", shippingCalendarView);

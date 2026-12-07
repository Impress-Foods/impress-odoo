import {registry} from "@web/core/registry";

const TOUR_NAME = "impress_sales_customizations_shipping_calendar";

registry.category("web_tour.tours").add(TOUR_NAME, {
    steps: () => [
        {
            content: "The order card shows the reference and ship-to",
            trigger: ".o_ship_card:contains('PO-TOUR-42'):contains('Tour customer')",
        },
        {
            content: "Open the popover",
            trigger: ".o_ship_card:contains('PO-TOUR-42')",
            run: "click",
        },
        {
            content: "The popover header shows the order and its customer ref",
            trigger: ".o_cw_popover .popover-header:contains('PO-TOUR-42')",
        },
        {
            content: "The popover offers the open delivery",
            trigger: ".o_cw_popover .o_ship_popover_deliveries",
        },
        {
            content: "Switch to month",
            trigger: ".o_view_scale_selector .scale_button_selection",
            run: "click",
        },
        {
            trigger: ".o_scale_button_month",
            run: "click",
        },
        {
            content: "Month cells show the compact card",
            trigger: ".fc-daygrid-day .o_ship_card:contains('PO-TOUR-42')",
        },
    ],
});

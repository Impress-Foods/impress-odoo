import {registry} from "@web/core/registry";
import {stepUtils} from "@stock_barcode/../tests/tours/tour_step_utils";

registry.category("web_tour.tours").add("impress_barcode_gs1_homonym_lot", {
    steps: () => [
        {
            trigger: ".o_barcode_line[data-barcode='00000000000024']",
            run: "scan 01000000000000241026123",
        },
        {
            trigger: ".o_barcode_line:contains('26123') .qty-done:contains('1')",
        },
        {
            trigger: ".o_barcode_client_action",
            run: "scan 01000000000000171026123",
        },
        {
            trigger:
                ".o_barcode_line[data-barcode='00000000000017'] .qty-done:contains('1')",
        },
        ...stepUtils.validateBarcodeOperation(),
    ],
});

import {expect, test} from "@odoo/hoot";
import {
    defineModels,
    makeMockEnv,
    mountWithCleanup,
    onRpc,
} from "@web/../tests/web_test_helpers";
import {mailModels} from "@mail/../tests/mail_test_helpers";
import {Component, xml} from "@odoo/owl";
import {user} from "@web/core/user";

import {BarcodeObject} from "@stock_barcode/barcode_object";
import BarcodePickingModel from "@stock_barcode/models/barcode_picking_model";

defineModels(mailModels);

const NOMENCLATURE = {id: 1, rule_ids: []};

function makeRecords() {
    return {
        "barcode.nomenclature": [NOMENCLATURE],
        "stock.picking": [
            {
                id: 1,
                name: "PICK/0001",
                origin: "SO0001",
                state: "assigned",
                move_ids: [100, 101],
                move_line_ids: [10],
                location_id: 1,
                location_dest_id: 2,
            },
        ],
        "stock.move": [
            {
                id: 100,
                product_id: 1,
                location_id: 1,
                location_dest_id: 2,
                product_uom_qty: 10,
                product_uom: 1,
                move_line_ids: [10],
            },
            {
                id: 101,
                product_id: 1,
                location_id: 1,
                location_dest_id: 2,
                product_uom_qty: 10,
                product_uom: 1,
                move_line_ids: [],
            },
        ],
        "stock.move.line": [
            {
                id: 10,
                move_id: 100,
                product_id: 1,
                product_uom_id: 1,
                location_id: 1,
                location_dest_id: 2,
                quantity: 10,
                qty_done: 0,
                picked: false,
                lot_id: false,
                lot_name: false,
                package_id: false,
                result_package_id: false,
                outermost_result_package_id: false,
                owner_id: false,
                is_entire_pack: false,
                dummy_id: false,
                description_picking: "Product A",
            },
        ],
        "product.product": [
            {
                id: 1,
                display_name: "Product A",
                uom_id: 1,
                tracking: "lot",
                is_kits: false,
            },
        ],
        "uom.uom": [{id: 1, name: "Unit", factor: 1}],
        "stock.location": [
            {id: 1, display_name: "WH/Stock", name: "Stock", usage: "internal"},
            {id: 2, display_name: "Partner", name: "Partner", usage: "customer"},
        ],
        "stock.picking.type": [],
        "res.partner": [],
        "stock.package": [],
        "stock.package.type": [],
        "stock.lot": [{id: 5, name: "LOT-Y", product_id: 1}],
        "product.uom": [],
        "mrp.bom": [],
        "mrp.bom.line": [],
    };
}

function makeBarcodeData(records) {
    return {
        actionId: 1,
        data: {
            records: records || makeRecords(),
            nomenclature_id: 1,
            config: {},
        },
        groups: {},
    };
}

class ModelHost extends Component {
    static template = xml`<div/>`;
    static props = {};
    setup() {
        this.model = new BarcodePickingModel("stock.picking", 1, this.env.services);
    }
}

async function makeModel(env) {
    if (!env) {
        env = await makeMockEnv();
    }
    const host = await mountWithCleanup(ModelHost, {env});
    return host.model;
}

test("a recreated move line keeps its reservation", async () => {
    const model = await makeModel();
    model.setData(makeBarcodeData());

    let line = model.pageLines.find((l) => l.id === 10);
    expect(line.reserved_uom_qty).toBe(10);
    expect(line.qty_done).toBe(0);

    // Simulate a lot/serial change from the line form: the move line is
    // recreated server-side with a new id, still reserved but not picked.
    const records = makeRecords();
    records["stock.picking"][0].move_line_ids = [11];
    records["stock.move.line"] = [{...records["stock.move.line"][0], id: 11}];
    model.cache.setCache(records);
    model._createState();

    line = model.pageLines.find((l) => l.id === 11);
    expect(line.reserved_uom_qty).toBe(10);
    expect(line.qty_done).toBe(0);
});

test("a scrap made from the picking is not an unreserved line", async () => {
    const model = await makeModel();
    const records = makeRecords();
    records["stock.picking"][0].move_ids.push(102);
    // The scrap location (99) is unknown to the cache, like its move line.
    records["stock.move"].push({
        id: 102,
        product_id: 1,
        location_id: 1,
        location_dest_id: 99,
        product_uom_qty: 1,
        product_uom: 1,
        move_line_ids: [12],
        scrap_id: 7,
    });
    model.setData(makeBarcodeData(records));

    expect(model.unreservedLines.map((line) => line.move_id)).toEqual([101]);
});

test("planned qty sums the demand of every move of a grouped line", async () => {
    const model = await makeModel();
    model.setData(makeBarcodeData());

    const groupedLine = {
        lines: [{move_id: 100}, {move_id: 101}],
        reserved_uom_qty: 20,
        qty_done: 0,
    };
    expect(model._getPlannedQty(groupedLine)).toBe(20);
});

test("picking a new lot reassigns the remaining reservation", async () => {
    onRpc("/stock_barcode/get_quants", () => ({records: {}}));
    const model = await makeModel();
    model.setData(makeBarcodeData());

    // 1 unit of lot X was picked on the initially reserved line (2 reserved).
    const lotXLine = model.pageLines.find((l) => l.id === 10);
    lotXLine.reserved_uom_qty = 2;
    lotXLine.qty_done = 1;
    model.selectedLineVirtualId = lotXLine.virtual_id;
    // Avoid `_setUser` firing a `stock.picking` write RPC the mock server doesn't know.
    model.record.user_id = user.userId;

    // Scanning 1 unit of lot Y creates a new line on the same move.
    await model._createNewLine({
        fieldsParams: {
            product_id: lotXLine.product_id,
            lot_id: model.cache.getRecord("stock.lot", 5),
            qty_done: 1,
        },
    });

    const lotYLine = model.currentState.lines.find(
        (l) => l.lot_id && l.lot_id.id === 5
    );
    expect(lotYLine).not.toBe(undefined);
    expect(lotXLine.reserved_uom_qty).toBe(1);
    expect(lotYLine.reserved_uom_qty).toBe(1);
});

test("reassigned reservation survives a full page reload", async () => {
    onRpc("/stock_barcode/get_quants", () => ({records: {}}));
    const env = await makeMockEnv();

    // Session 1: pick 1 unit of lot X, then 1 unit of lot Y on a 2-unit move.
    const model = await makeModel(env);
    model.setData(makeBarcodeData());
    const lotXLine = model.pageLines.find((l) => l.id === 10);
    lotXLine.reserved_uom_qty = 2;
    lotXLine.qty_done = 1;
    model.selectedLineVirtualId = lotXLine.virtual_id;
    model.record.user_id = user.userId;
    await model._createNewLine({
        fieldsParams: {
            product_id: lotXLine.product_id,
            lot_id: model.cache.getRecord("stock.lot", 5),
            qty_done: 1,
        },
    });
    expect(lotXLine.reserved_uom_qty).toBe(1);

    // Full reload: the server now stores one picked move line per lot, so the
    // model must derive each line's reservation from its `quantity`.
    const baseLine = makeRecords()["stock.move.line"][0];
    const records = makeRecords();
    records["stock.picking"][0].move_line_ids = [10, 11];
    records["stock.move"][0].move_line_ids = [10, 11];
    records["stock.move.line"] = [
        {...baseLine, lot_name: "LOT-X", quantity: 1, qty_done: 1, picked: true},
        {...baseLine, id: 11, lot_id: 5, quantity: 1, qty_done: 1, picked: true},
    ];

    const reloaded = await makeModel(env);
    reloaded.setData(makeBarcodeData(records));

    const reloadedLotX = reloaded.pageLines.find((l) => l.id === 10);
    const reloadedLotY = reloaded.pageLines.find((l) => l.id === 11);
    expect(reloadedLotX.reserved_uom_qty).toBe(1);
    expect(reloadedLotY.reserved_uom_qty).toBe(1);
    expect(reloadedLotX.qty_done).toBe(1);
    expect(reloadedLotY.qty_done).toBe(1);
});

test("planned qty is reported for an unreserved move", async () => {
    const model = await makeModel();
    model.setData(makeBarcodeData());

    const line = model.unreservedLines.find((l) => l.move_id === 101);
    expect(line).not.toBe(undefined);
    expect(model._getPlannedQty(line)).toBe(10);
});

test("a split (copied) line does not steal the sibling reservation", async () => {
    const model = await makeModel();
    model.setData(makeBarcodeData());

    // 1 unit of lot X picked, 1 still reserved on the same line.
    const lotXLine = model.pageLines.find((l) => l.id === 10);
    lotXLine.reserved_uom_qty = 2;
    lotXLine.qty_done = 1;
    model.selectedLineVirtualId = lotXLine.virtual_id;
    model.record.user_id = user.userId;

    // Splitting copies the line and manages the reservation itself, so the
    // source line must keep its full remaining reservation.
    await model._createNewLine({
        copyOf: lotXLine,
        fieldsParams: {product_id: lotXLine.product_id, qty_done: 1},
    });
    expect(lotXLine.reserved_uom_qty).toBe(2);
});

test("no reservation is reassigned to a package line", async () => {
    const model = await makeModel();
    model.setData(makeBarcodeData());

    const donor = model.pageLines.find((l) => l.id === 10);
    donor.reserved_uom_qty = 2;
    donor.qty_done = 1;

    const packageLine = {
        move_id: donor.move_id,
        product_id: donor.product_id,
        location_id: donor.location_id,
        location_dest_id: donor.location_dest_id,
        reserved_uom_qty: 0,
        qty_done: 1,
        package_id: {id: 99},
        result_package_id: {id: 99},
    };
    model._stealSiblingReservation(packageLine);
    expect(packageLine.reserved_uom_qty).toBe(0);
    expect(donor.reserved_uom_qty).toBe(2);
});

// GS1 lot resolution

const GTINS = {1: "00000000000017", 2: "00000000000024", 3: "00000000000031"};
const SERVER_LOTS = [
    {id: 5, name: "26123", product_id: 1},
    {id: 6, name: "26123", product_id: 2},
    {id: 7, name: "126123", product_id: 2},
];

function gs1Data(productId, lotName) {
    return [
        {type: "product", code: GTINS[productId], value: GTINS[productId]},
        {type: "lot", code: lotName, value: lotName},
    ];
}

// Mimics the server's partial match on numeric names.
function mockLotServer({beforeReply} = {}) {
    const requests = [];
    onRpc("/stock_barcode/get_specific_barcode_data", async (request) => {
        const {params} = await request.json();
        requests.push(params);
        if (beforeReply) {
            await beforeReply(requests.length);
        }
        const names = params.barcodes_by_model["stock.lot"] || [];
        const productLeaf = params.domains_by_model?.["stock.lot"]?.[0];
        return {
            "stock.lot": SERVER_LOTS.filter(
                (lot) =>
                    names.some((name) => lot.name.includes(String(Number(name)))) &&
                    (!productLeaf || lot.product_id === productLeaf[2])
            ),
        };
    });
    return requests;
}

async function makeGs1Model({cachedLots = [], useCreateLots = false} = {}) {
    const records = makeRecords();
    Object.assign(records["stock.picking"][0], {
        use_existing_lots: true,
        use_create_lots: useCreateLots,
        company_id: 1,
    });
    records["barcode.nomenclature"] = [{...NOMENCLATURE, is_gs1_nomenclature: true}];
    const template = records["product.product"][0];
    records["product.product"] = [1, 2, 3].map((id) => ({
        ...template,
        id,
        barcode: GTINS[id],
        tracking: id === 3 ? "none" : "lot",
    }));
    records["stock.lot"] = cachedLots;
    const model = await makeModel();
    model.setData(makeBarcodeData(records));
    model.parser.parse_barcode = (barcode) => gs1Data(...barcode.split("|"));
    return model;
}

// Same steps as `processBarcode`, up to the parsing.
async function parse(model, productId, lotName) {
    const barcode = `${productId}|${lotName}`;
    const barcodeObject = new BarcodeObject(barcode);
    await barcodeObject.setRecords();
    await model._getMissingRecords();
    return model._parseBarcode(barcode, model.getFetchFilters());
}

test("a lot is found when only another product's homonym is cached", async () => {
    const requests = mockLotServer();
    const model = await makeGs1Model({cachedLots: [SERVER_LOTS[0]]});
    const data = await parse(model, 2, "26123");
    expect(data.lot.id).toBe(6);
    expect(data.lotName).toBe(undefined);
    expect(requests.length).toBe(1);
    expect(requests[0].domains_by_model).toEqual({
        all: [["company_id", "in", [false, 1]]],
        "stock.lot": [["product_id", "=", 2]],
    });
    expect(requests[0].context.allowed_company_ids).toEqual([1]);

    // The lot is now cached.
    expect((await parse(model, 2, "26123")).lot.id).toBe(6);
    expect(requests.length).toBe(1);
});

test("a lot already cached for its product needs no request", async () => {
    const requests = mockLotServer();
    const model = await makeGs1Model({cachedLots: SERVER_LOTS.slice(0, 2)});
    expect((await parse(model, 2, "26123")).lot.id).toBe(6);
    expect(requests.length).toBe(0);
});

test("a lot is found when its name is still being fetched", async () => {
    let reply = null;
    const pending = new Promise((resolve) => {
        reply = resolve;
    });
    mockLotServer({beforeReply: (count) => (count === 1 ? pending : undefined)});
    const model = await makeGs1Model();
    const first = parse(model, 1, "26123");
    const second = await parse(model, 2, "26123");
    expect(second.lot.id).toBe(6);
    reply();
    expect((await first).lot.id).toBe(5);
});

test("a lot is found after its first request failed", async () => {
    mockLotServer({
        beforeReply: (count) => {
            if (count === 1) {
                throw new Error("network");
            }
        },
    });
    const model = await makeGs1Model();
    await expect(parse(model, 2, "26123")).rejects.toThrow();
    expect((await parse(model, 2, "26123")).lot.id).toBe(6);
});

test("an unknown lot is rejected without touching the lines", async () => {
    mockLotServer();
    const model = await makeGs1Model();
    const notifications = [];
    model.notification = (message) => notifications.push(message);
    const before = JSON.stringify(model.currentState.lines);
    await model._processBarcode("1|9999");
    expect(notifications).toEqual(["The lot 9999 doesn't exist for this product."]);
    expect(JSON.stringify(model.currentState.lines)).toBe(before);
    expect(model.linesToSave).toEqual([]);
});

for (const useCreateLots of [false, true]) {
    test(`a failed check asks to rescan (create lots: ${useCreateLots})`, async () => {
        mockLotServer({
            beforeReply: () => {
                throw new Error("network");
            },
        });
        const model = await makeGs1Model({cachedLots: [SERVER_LOTS[0]], useCreateLots});
        const notifications = [];
        model.notification = (message) => notifications.push(message);
        // A selected tracked line is what could turn the barcode into a lot name.
        model.selectedLineVirtualId = model.pageLines[0].virtual_id;
        await model._processBarcode("2|26123");
        expect(notifications).toEqual([
            "The lot 26123 could not be verified. Please scan it again.",
        ]);
        expect(model.linesToSave).toEqual([]);
        expect(model.pageLines[0].lot_name).toBe(false);
    });
}

test("an unknown lot is kept as a new lot name when creation is allowed", async () => {
    mockLotServer();
    const model = await makeGs1Model({useCreateLots: true});
    const data = await parse(model, 2, "9999");
    expect(data.lotName).toBe("9999");
    expect(data.lotError).toBe(undefined);
    // Leading zeros are significant for a new lot.
    expect((await parse(model, 2, "026123")).lotName).toBe("026123");
});

test("leading zeros are tolerated but partial matches are not", async () => {
    mockLotServer();
    const model = await makeGs1Model();
    expect((await parse(model, 2, "026123")).lot.id).toBe(6);
    const data = await parse(model, 2, "6123");
    expect(data.lot).toBe(undefined);
    expect(data.lotError).not.toBe(undefined);
});

test("the lot of an untracked product is ignored", async () => {
    const requests = mockLotServer();
    const model = await makeGs1Model({cachedLots: [SERVER_LOTS[0]]});
    const data = await parse(model, 3, "26123");
    expect(data.lotName).toBe(undefined);
    expect(data.lotError).toBe(undefined);
    expect(requests.length).toBe(0);
});

test("a manufacturing order never rejects an unknown lot", async () => {
    mockLotServer();
    const model = await makeGs1Model();
    model.resModel = "mrp.production";
    const data = await parse(model, 2, "9999");
    expect(data.lotName).toBe("9999");
    expect(data.lotError).toBe(undefined);
});

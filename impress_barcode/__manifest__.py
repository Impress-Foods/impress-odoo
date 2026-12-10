{
    "name": "Impress Barcode Tweaks",
    "summary": """
        Customizations to barcode app
    """,
    "author": "Cédric Paradis",
    "website": "https://github.com/Impress-Foods/impress-odoo",
    "category": "Hidden",
    "version": "19.0.1.0.6",
    "license": "GPL-2",
    "depends": [
        "stock",
        "stock_barcode",
        "stock_barcode_mrp",
    ],
    "data": [
        "views/stock_picking_views.xml",
        "views/stock_scrap_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "impress_barcode/static/src/**/*.js",
            "impress_barcode/static/src/**/*.xml",
            "impress_barcode/static/src/**/*.scss",
        ],
        "web.assets_unit_tests": [
            "impress_barcode/static/tests/*.test.js",
        ],
        "web.assets_tests": [
            "impress_barcode/static/tests/tours/**/*.js",
        ],
    },
}

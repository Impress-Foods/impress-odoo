{
    "name": "impress_sales_customizations",
    "version": "19.0.1.4.0",
    "depends": ["base", "sale_management", "sale_stock", "stock_delivery"],
    "author": "Cédric Paradis",
    "website": "https://github.com/Impress-Foods/impress-odoo",
    "category": "Sales",
    "summary": """Customizations for the sales module""",
    "license": "GPL-2",
    "data": [
        "views/sale_order_views.xml",
        "views/sale_order_shipping_calendar_views.xml",
        "report/contact_widget_templates.xml",
        "report/report_commercial_invoice.xml",
        "views/product_template_views.xml",
        "views/res_partner_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "impress_sales_customizations/static/src/**/*.js",
            "impress_sales_customizations/static/src/**/*.xml",
            "impress_sales_customizations/static/src/shipping_calendar/*.scss",
        ],
        "web.assets_tests": [
            "impress_sales_customizations/static/tests/tours/**/*.js",
        ],
        "web.report_assets_common": [
            "impress_sales_customizations/static/src/report.scss",
            "impress_sales_customizations/static/src/**/*.js",
            "impress_sales_customizations/static/src/**/*.xml",
        ],
    },
}

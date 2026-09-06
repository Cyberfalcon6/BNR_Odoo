{
    'name': 'BNR Exchange Rate',
    'version': '19.0.1.0.0',
    'category': 'Accounting/Accounting',
    'summary': 'Sync exchange rates from the National Bank of Rwanda (BNR)',
    'description': """
Sync foreign-currency exchange rates from the National Bank of Rwanda (BNR)
into Odoo, on a schedule and on demand.
""",
    'author': 'Japhet Niyogakiza',
    'website': 'https://www.bnr.rw',
    'license': 'LGPL-3',
    'depends': [
        'account',
    ],
    'data': [
        'data/ir_cron.xml',
        'views/res_currency_rate_views.xml',
        'views/res_currency_views.xml',
        'views/res_config_settings_views.xml',
        'views/bnr_menus.xml',
    ],
    'assets': {},
    'installable': True,
    'application': True,
}
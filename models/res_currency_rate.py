from odoo import fields, models


class ResCurrencyRate(models.Model):
    """Extension of the dated exchange-rate row.

    Odoo stores a single ``rate`` per (currency, date, company). BNR publishes
    three numbers (buying / selling / average); we put the *average* into the
    standard rate and keep the other two here for reference, plus a marker of
    where the row came from.
    """

    _inherit = "res.currency.rate"

    bnr_average_rate = fields.Float(
        string="BNR Average Rate",
        digits=(12, 6),
        help="Average rate (company currency per 1 unit of this currency) as "
        "published by the National Bank of Rwanda. Stored so it can be charted; "
        "the authoritative value Odoo uses is still the standard 'rate' field.",
    )
    bnr_buying_rate = fields.Float(
        string="BNR Buying Rate",
        digits=(12, 6),
        help="Buying rate as published by the National Bank of Rwanda.",
    )
    bnr_selling_rate = fields.Float(
        string="BNR Selling Rate",
        digits=(12, 6),
        help="Selling rate as published by the National Bank of Rwanda.",
    )
    source = fields.Selection(
        selection=[("manual", "Manual"), ("bnr", "BNR")],
        string="Rate Source",
        default="manual",
        required=True,
        help="Where this rate came from. Rows created by the BNR sync are marked 'BNR'.",
    )

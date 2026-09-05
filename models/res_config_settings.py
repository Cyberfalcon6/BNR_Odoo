from datetime import timedelta

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    """Settings -> BNR Exchange Rate section.

    Each ``config_parameter`` field is a thin wrapper: reading the settings page
    loads the value from ``ir.config_parameter``, saving writes it back. No extra
    storage of our own.
    """

    _inherit = "res.config.settings"

    bnr_base_url = fields.Char(
        string="BNR API Base URL",
        config_parameter="bnr_odoo.base_url",
        default="https://fxrates.bnr.rw",
        help="Root URL of the BNR Exchange Rate API.",
    )
    bnr_api_key = fields.Char(
        string="BNR API Key",
        config_parameter="bnr_odoo.api_key",
        help="Key issued by BNR; sent as the 'x-api-key' request header. "
        "Required — the API rejects unauthenticated calls.",
    )
    bnr_active_only = fields.Boolean(
        string="Sync active currencies only",
        config_parameter="bnr_odoo.active_only",
        default=True,
        help="When enabled, the sync only fetches rates for currencies that are "
        "currently active in Odoo.",
    )
    bnr_cron_hour = fields.Float(
        string="Daily sync time",
        config_parameter="bnr_odoo.cron_hour",
        default=6.0,
        help="Time of day (24h, e.g. 6.5 = 06:30) the scheduled sync runs.",
    )

    def set_values(self):
        """Persist the settings, then push the chosen time onto the cron."""
        super().set_values()
        cron = self.env.ref("BNR_Odoo.ir_cron_bnr_sync", raise_if_not_found=False)
        if not cron:
            return
        hour = float(self.bnr_cron_hour or 0.0)
        hours, minutes = int(hour), round((hour % 1) * 60)
        now = fields.Datetime.now()
        nextcall = now.replace(hour=hours % 24, minute=minutes, second=0, microsecond=0)
        if nextcall <= now:
            nextcall += timedelta(days=1)
        cron.sudo().write({"nextcall": nextcall})

    def action_bnr_sync_now(self):
        """Manual trigger from the settings page."""
        self.ensure_one()
        return self.env["res.currency"].action_bnr_sync_rates()

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# BNR "Exchange Rate API" configuration
#
# Official, token-protected service documented by the National Bank of Rwanda.
#   Base URL : https://fxrates.bnr.rw
#   Endpoint : GET /ExchangeRate?start_date=&end_date=[&currency_name=]
#   Auth     : request header  x-api-key: <key>   (set the key in Settings)
#   Response : JSON list of
#              {id, currency_name, average_rate, buying_rate, selling_rate,
#               post_date (ISO-8601), created_at (ISO-8601)}
# Omitting `currency_name` returns every currency for the window in one call.
#
# Reality vs. the published doc: `post_date`/`created_at` come back as plain
# `YYYY/MM/DD` (not the ISO datetime the doc shows), and rate strings may carry
# thousands separators ("1,308.81").
# --------------------------------------------------------------------------
DEFAULT_BASE_URL = "https://fxrates.bnr.rw"
EXCHANGE_RATE_PATH = "/ExchangeRate"
API_KEY_HEADER = "x-api-key"
API_DATE_FORMAT = "%Y-%m-%d"           # format we SEND for start_date / end_date
BNR_TZ = ZoneInfo("Africa/Kigali")     # to turn an ISO post_date into a calendar date
LOOKBACK_DAYS = 10                     # BNR skips weekends/holidays; ask for a window
REQUEST_TIMEOUT = 30                   # seconds


class ResCurrency(models.Model):
    _inherit = "res.currency"

    # ------------------------------------------------------------------
    # Small parsing helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _bnr_to_float(value):
        """BNR returns every rate as a string, to preserve precision."""
        if value in (None, ""):
            return 0.0
        return float(str(value).replace(",", ""))

    @staticmethod
    def _bnr_parse_date(value):
        """Turn a BNR ``post_date`` into a calendar date.

        The live API returns plain ``YYYY/MM/DD`` (the published doc's
        ``2024-08-08T22:00:00.000Z`` ISO form is also handled, just in case: it
        is local midnight in Kigali, so convert before taking the date).
        """
        if not value:
            return None
        text = str(value).strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return (parsed.astimezone(BNR_TZ) if parsed.tzinfo else parsed).date()
        except ValueError:
            pass
        for fmt in ("%Y/%m/%d", "%Y-%m-%d", "%d-%b-%y"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        return None

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    @api.model
    def _bnr_get_config(self):
        """Read the module settings from ``ir.config_parameter``."""
        icp = self.env["ir.config_parameter"].sudo()
        return {
            "base_url": (icp.get_param("bnr_odoo.base_url") or DEFAULT_BASE_URL).rstrip("/"),
            "api_key": icp.get_param("bnr_odoo.api_key") or "",
            "active_only": icp.get_param("bnr_odoo.active_only", "True") == "True",
        }

    def _bnr_session(self, config):
        """Build a requests session carrying the API key header."""
        session = requests.Session()
        session.headers["Accept"] = "application/json"
        if config["api_key"]:
            session.headers[API_KEY_HEADER] = config["api_key"]
        return session

    # ------------------------------------------------------------------
    # Remote call
    # ------------------------------------------------------------------
    def _bnr_fetch_rates(self, session, config, currency_names=None):
        """One call to ``/ExchangeRate`` for the whole look-back window.

        Returns ``{currency_name: {'date', 'buying', 'selling', 'average'}}``,
        keeping only the most recent ``post_date`` per currency. ``currency_names``
        (a set) restricts what we keep; ``None`` keeps everything.
        """
        today = fields.Date.context_today(self)
        params = {
            "start_date": (today - timedelta(days=LOOKBACK_DAYS)).strftime(API_DATE_FORMAT),
            "end_date": today.strftime(API_DATE_FORMAT),
        }
        response = session.get(
            config["base_url"] + EXCHANGE_RATE_PATH, params=params, timeout=REQUEST_TIMEOUT
        )
        response.raise_for_status()

        payload = response.json()
        if not isinstance(payload, list):
            return {}

        latest = {}
        for row in payload:
            name = row.get("currency_name")
            if not name or (currency_names is not None and name not in currency_names):
                continue
            row_date = self._bnr_parse_date(row.get("post_date"))
            if not row_date:
                continue
            known = latest.get(name)
            if known and known["date"] >= row_date:
                continue
            
            latest[name] = {
                "date": row_date,
                "buying": self._bnr_to_float(row.get("buying_rate")),
                "selling": self._bnr_to_float(row.get("selling_rate")),
                "average": self._bnr_to_float(row.get("average_rate")),
            }
        return latest

    # ------------------------------------------------------------------
    # Writing rates
    # ------------------------------------------------------------------
    def _bnr_upsert_rate(self, company, rate_date, data):
        """Create or update the ``res.currency.rate`` row for (self, company, date).

        BNR quotes ``average`` = company-currency units (RWF) per 1 unit of
        ``self``. Odoo's ``rate`` is the mirror image: units of ``self`` per 1
        unit of the company currency -> ``1 / average``. This matches how Odoo
        core writes rates (see ``currency_rate_live._generate_currency_rates``).
        """
        self.ensure_one()
        Rate = self.env["res.currency.rate"]
        average = data["average"]
        if average <= 0:
            return Rate

        vals = {
            "rate": 1.0 / average,
            "bnr_average_rate": average,
            "bnr_buying_rate": data["buying"],
            "bnr_selling_rate": data["selling"],
            "source": "bnr",
        }
        existing = Rate.search(
            [
                ("currency_id", "=", self.id),
                ("company_id", "=", company.id),
                ("name", "=", rate_date),
            ],
            limit=1,
        )
        if existing:
            existing.write(vals)
            return existing
        return Rate.create(
            dict(vals, currency_id=self.id, company_id=company.id, name=rate_date)
        )

    # ------------------------------------------------------------------
    # Orchestration
    # ------------------------------------------------------------------
    def _bnr_sync(self):
        """Sync BNR rates for the currencies in ``self``.

        With an empty recordset it auto-selects the currencies to sync from the
        settings ("active only" toggle). The company currency is always excluded.
        Returns the recordset of currencies that were actually updated.
        """
        config = self._bnr_get_config()
        company = self.env.company
        base_currency = company.currency_id

        currencies = self
        if not currencies:
            domain = [("id", "!=", base_currency.id)]
            if config["active_only"]:
                domain.append(("active", "=", True))
            else:
                domain.append(("active", "in", [True, False]))
            currencies = self.search(domain)
        currencies = currencies - base_currency
        if not currencies:
            return self.browse()

        if not config["api_key"]:
            raise UserError(_(
                "Set the BNR API key first: Settings > BNR Exchange Rate > API key."
            ))

        session = self._bnr_session(config)
        wanted = set(currencies.mapped("name"))
        try:
            rates = self._bnr_fetch_rates(session, config, wanted)
        except requests.HTTPError as error:
            body = error.response.text if error.response is not None else str(error)
            _logger.warning("BNR: API returned an error (%s)", body)
            raise UserError(_("BNR API error: %s", body))
        except requests.RequestException as error:
            _logger.warning("BNR: cannot reach %s (%s)", config["base_url"], error)
            raise UserError(_("Could not reach the BNR API: %s", error))

        updated = self.browse()
        for currency in currencies:
            data = rates.get(currency.name)
            if not data or data["average"] <= 0:
                _logger.info("BNR: no rate for %s in the window", currency.name)
                continue
            currency._bnr_upsert_rate(company, data["date"], data)
            updated |= currency
            _logger.info(
                "BNR: %s -> %s RWF (%s)", currency.name, data["average"], data["date"]
            )

        _logger.info(
            "BNR: sync finished, %s of %s currencies updated", len(updated), len(currencies)
        )
        return updated

    @api.model
    def _bnr_cron_sync(self):
        """Entry point called by the scheduled action (ir.cron)."""
        self._bnr_sync()
        return True

    def action_bnr_sync_rates(self):
        """Button / server action: sync selected currencies (or all when none)."""
        updated = self._bnr_sync()
        if updated:
            message = _("Updated %s currency(ies) from BNR.", len(updated))
            kind = "success"
        else:
            message = _("No rates were updated.")
            kind = "warning"
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("BNR Exchange Rates"),
                "message": message,
                "type": kind,
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

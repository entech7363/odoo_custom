from datetime import timedelta

from odoo import api, fields, models

LOG_RETENTION_DAYS = 90
RESULTS = [
    ('verified', "Verified"),
    ('not_found', "Not Found"),
    ('bad_request', "Bad Request"),
    ('rate_limited', "Too Many Attempts"),
    ('captcha', "Captcha Failed"),
    # results of the former API key endpoint (removed in 18.0.2.0.0), kept for older history lines
    ('unauthorized', "Wrong / Missing Key"),
    ('forbidden_ip', "IP Not Allowed"),
]


class SafexVerifyApiLog(models.Model):
    """One check made on the public verification page (/safex/verify): the call history. Also used to
    count the recent checks of a visitor for the attempt limit (stored in the database: shared by all
    the Odoo workers). The IMEI is never stored."""
    _name = 'safex.verify.api.log'
    _description = "SafeX Device Verification Check"
    _order = 'id desc'
    _log_access = False

    create_date = fields.Datetime(string="Date", default=fields.Datetime.now, readonly=True, index=True)
    remote_ip = fields.Char(string="Visitor IP", readonly=True, index=True)
    serial_no = fields.Char(string="Serial Number", readonly=True)
    result = fields.Selection(RESULTS, readonly=True, index=True)

    @api.model
    def _count_recent(self, domain, seconds=60):
        since = fields.Datetime.now() - timedelta(seconds=seconds)
        return self.sudo().search_count(domain + [('create_date', '>=', since)])

    @api.autovacuum
    def _gc_old_logs(self):
        limit = fields.Datetime.now() - timedelta(days=LOG_RETENTION_DAYS)
        self.sudo().search([('create_date', '<', limit)]).unlink()

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    safex_verify_help_html = fields.Html(
        string="Verification Help / Contact Text", translate=True,
        help="Shown on the public verification page when a device is not found, and in its support strip.")

from odoo import fields, models

PARAM_PREFIX = 'safex_verify_api.public_'


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    safex_public_verify_enabled = fields.Boolean(
        string="Enable Public Verification Page", config_parameter=PARAM_PREFIX + 'enabled')
    safex_public_verify_rate_limit = fields.Integer(
        string="Checks per Minute (Visitor)", config_parameter=PARAM_PREFIX + 'rate_limit', default=10)
    safex_public_verify_captcha = fields.Boolean(
        string="Require Captcha", config_parameter=PARAM_PREFIX + 'captcha',
        help="Uses Google reCAPTCHA v3 (module google_recaptcha with its keys set). Ignored until then.")
    safex_public_verify_captcha_available = fields.Boolean(compute='_compute_safex_public_verify_captcha_available')
    safex_verify_help_html = fields.Html(related='company_id.safex_verify_help_html', readonly=False)

    def _compute_safex_public_verify_captcha_available(self):
        available = self.env['ir.module.module'].sudo().search_count(
            [('name', '=', 'google_recaptcha'), ('state', '=', 'installed')]) > 0
        for settings in self:
            settings.safex_public_verify_captcha_available = available

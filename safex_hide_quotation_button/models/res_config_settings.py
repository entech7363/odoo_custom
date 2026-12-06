# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    hide_email_access_button = fields.Boolean(
        string="Hide Email Access Button",
        config_parameter='safex_hide_quotation_button.hide_email_access_button',
    )

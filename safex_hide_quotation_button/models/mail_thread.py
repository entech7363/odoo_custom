# -*- coding: utf-8 -*-
from odoo import models
from odoo.tools import str2bool

HIDE_PARAM = 'safex_hide_quotation_button.hide_email_access_button'


class MailThread(models.AbstractModel):
    _inherit = 'mail.thread'

    def _notify_by_email_prepare_rendering_context(self, message, msg_vals=False, model_description=False,
                                                     force_email_company=False, force_email_lang=False):
        """Settings -> General Settings: ``Hide Email Access Button`` drops only the "View ..." button
        from every email. ``has_button_access`` is left untouched, so the heading (document number)
        and the company footer, which the notification layout derives from it, still show."""
        render_context = super()._notify_by_email_prepare_rendering_context(
            message, msg_vals=msg_vals, model_description=model_description,
            force_email_company=force_email_company, force_email_lang=force_email_lang,
        )
        param = self.env['ir.config_parameter'].sudo().get_param(HIDE_PARAM, 'False')
        render_context['safex_hide_email_button'] = str2bool(param, default=False)
        return render_context

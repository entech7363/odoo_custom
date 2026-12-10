from odoo import api, fields, models


class BaseDocumentLayout(models.TransientModel):
    _inherit = 'base.document.layout'

    safex_document_text_color = fields.Char(related='company_id.safex_document_text_color', readonly=False)
    # Clear button of the text colour (same trick as the standard colour Reset button: a checkbox
    # under the button; unticking it empties the colour, i.e. the normal print colours).
    safex_has_text_color = fields.Boolean(compute='_compute_safex_has_text_color', readonly=False)
    safex_invoice_signatory = fields.Char(related='company_id.safex_invoice_signatory', readonly=False)
    safex_invoice_signature = fields.Image(related='company_id.safex_invoice_signature', readonly=False)
    safex_company_seal = fields.Image(related='company_id.safex_company_seal', readonly=False)

    @api.depends('safex_document_text_color')
    def _compute_safex_has_text_color(self):
        for wizard in self:
            wizard.safex_has_text_color = bool(wizard.safex_document_text_color)

    @api.onchange('safex_has_text_color')
    def _onchange_safex_has_text_color(self):
        for wizard in self:
            if not wizard.safex_has_text_color:
                wizard.safex_document_text_color = False

    @api.depends('safex_document_text_color')
    def _compute_preview(self):
        # The preview renders web.styles_company_report with this wizard as the company: refresh it
        # when the text colour changes.
        return super()._compute_preview()

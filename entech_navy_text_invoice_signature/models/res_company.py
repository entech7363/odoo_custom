from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    safex_document_text_color = fields.Char(
        string="Document Text Colour",
        help="Colour of the text of every printed document of this company (quotations, orders, "
             "invoices, delivery slips, RMA documents...). Empty: the standard dark grey.")
    safex_invoice_signatory = fields.Char(
        string="Invoice Signatory",
        help="Printed under the signature on customer invoices, e.g. \"Anand Raveendran, Accounts Manager\".")
    safex_invoice_signature = fields.Image(
        string="Invoice Signature", max_width=600, max_height=300,
        help="Signature printed on every customer invoice of this company (PNG with a transparent "
             "background looks best).")
    safex_company_seal = fields.Image(
        string="Company Seal", max_width=500, max_height=500,
        help="Seal / stamp printed next to the signature on customer invoices.")

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        if any(vals.get('safex_document_text_color') for vals in vals_list):
            companies._update_asset_style()
        return companies

    def write(self, vals):
        res = super().write(vals)
        if 'safex_document_text_color' in vals:
            # The report styles of all the companies are one generated stylesheet (web).
            self._update_asset_style()
        return res

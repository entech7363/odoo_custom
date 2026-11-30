from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.tools import is_html_empty

class SaleOrder(models.Model):
    _name = 'sale.order'
    _inherit = ['sale.order', 'entech.revision.mixin']

    # Line edits in these states (the customer has seen the quotation) raise the revision.
    _revision_states = ('sent', 'to_approve', 'sale')

    Customer_RFQ = fields.Char(string="RFQ NO")
    Customer_RFQ_date = fields.Date(string="RFQ Date")
    Customer_Purchase = fields.Char(string="PO Number")
    Customer_Purchase_date = fields.Date(string="PO Date")
    Customer_Delivery = fields.Char(string="Place of Delivery")
    #Customer_Number = fields.Char(string="Customer Number")

    For_Company=fields.Char(string="Company Name")
    delivery_schedule = fields.Char(string='Delivery Schedule')
    # poc_name = fields.Char(string="POC")
    revision_number = fields.Integer(
        string="Revision Number", default=0, copy=False,
        help="Raised automatically when the lines of a sent quotation or confirmed order change; "
             "can also be set by hand.")
    revision_message_id = fields.Many2one('mail.message', copy=False, readonly=True)
    poc_id = fields.Many2one('res.partner', string='Point of Contact',
                             domain="[('parent_id', '=', partner_id), ('type', '=', 'contact')]")

    @api.onchange('partner_id')
    def _onchange_partner_id_set_poc(self):
        for order in self:
            if order.partner_id:
                if order.partner_id.type == 'contact' and order.partner_id.parent_id:

                    order.poc_id = order.partner_id
                else:

                    child_contact = self.env['res.partner'].search([
                        ('parent_id', '=', order.partner_id.id),
                        ('type', '=', 'contact')
                    ], limit=1)
                    order.poc_id = child_contact or False
            else:
                order.poc_id = False

    def _revision_line_values(self, line):
        return [line.product_id.id or 0, '%.6f' % line.product_uom_qty, line.product_uom.id or 0,
                '%.6f' % line.price_unit, '%.6f' % (line.discount or 0.0), sorted(line.tax_id._origin.ids)]

    def _revision_lines(self):
        # Down payment lines are added by invoicing, not by a change of the quotation.
        return super()._revision_lines().filtered(lambda line: not line.is_downpayment)

    @api.onchange('order_line', 'currency_id')
    def _onchange_lines_revision_number(self):
        self._revision_onchange()

    def write(self, vals):
        return self._revision_write(lambda orders, values: super(SaleOrder, orders).write(values), vals)

    def _remove_revision_messages(self):
        super()._remove_revision_messages()
        # Lines logged by the former "Revision Number" field tracking.
        field = self.env['ir.model.fields'].sudo()._get('sale.order', 'revision_number')
        trackings = self.env['mail.tracking.value'].sudo().search([
            ('field_id', '=', field.id),
            ('mail_message_id.model', '=', 'sale.order'),
            ('mail_message_id.res_id', '=', self.id),
        ])
        messages = trackings.mail_message_id
        trackings.unlink()
        messages.filtered(
            lambda m: not m.tracking_value_ids and not m.attachment_ids and is_html_empty(m.body)
        ).unlink()

    def _prepare_invoice(self):
        values = super()._prepare_invoice()
        values['narration'] = ''
        return values









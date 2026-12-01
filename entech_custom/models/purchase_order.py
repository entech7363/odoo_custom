from odoo import api, fields, models


class PurchaseOrder(models.Model):
    _name = 'purchase.order'
    _inherit = ['purchase.order', 'entech.revision.mixin']

    # Line edits in these states (the vendor has seen the order) raise the revision.
    _revision_states = ('sent', 'to_approve', 'purchase')

    Quotation_number = fields.Char(string="Quotation Number")
    Quotation_date = fields.Date(string="Quotation Date")
    Order_Number = fields.Char(string="Our Ref")
    Order_Date = fields.Date(string="Order Date")
    Customer_Delivery = fields.Char(string="Place of Delivery")
    #Reference_Number = fields.Char(string="Reference Number")
    #Delivery_Type = fields.Char(string="Delivery Type")
    #Receipt_Number = fields.Char(string="Receipt Number")

    revision_number = fields.Integer(
        string="Revision No.", default=0, copy=False,
        help="Raised automatically when the lines of a sent RFQ or confirmed order change; can also be set by hand.")
    revision_display_name = fields.Char(
        string="Revised Reference", compute='_compute_revision_display_name',
        help="Order reference with its revision, e.g. P00713/R2 (used on the printed report).")
    revision_message_id = fields.Many2one('mail.message', copy=False, readonly=True)

    @api.depends('name', 'revision_number')
    def _compute_revision_display_name(self):
        for order in self:
            order.revision_display_name = (
                f"{order.name}/R{order.revision_number}" if order.revision_number else order.name)

    def _revision_line_values(self, line):
        return [line.product_id.id or 0, '%.6f' % line.product_qty, line.product_uom.id or 0,
                '%.6f' % line.price_unit, '%.6f' % (line.discount or 0.0), sorted(line.taxes_id._origin.ids)]

    @api.onchange('order_line', 'currency_id')
    def _onchange_lines_revision_number(self):
        self._revision_onchange()

    def write(self, vals):
        return self._revision_write(lambda orders, values: super(PurchaseOrder, orders).write(values), vals)


class PurchaseOrderLine(models.Model):
    _name = 'purchase.order.line'
    _inherit = ['purchase.order.line', 'entech.revision.line.mixin']

    @api.model_create_multi
    def create(self, vals_list):
        return self._revision_orders_create(
            lambda lines, values: super(PurchaseOrderLine, lines).create(values), vals_list)

    def write(self, vals):
        return self._revision_orders_change(
            lambda lines, values: super(PurchaseOrderLine, lines).write(values), vals)

    def unlink(self):
        return self._revision_orders_change(lambda lines: super(PurchaseOrderLine, lines).unlink())

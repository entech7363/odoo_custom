# your_module/models/sale_order_line.py
from odoo import api, fields, models


class SaleOrderLine(models.Model):
    _name = 'sale.order.line'
    _inherit = ['sale.order.line', 'entech.revision.line.mixin']

    lead_time = fields.Integer(string='Lead Time(Days)')

    @api.model_create_multi
    def create(self, vals_list):
        return self._revision_orders_create(
            lambda lines, values: super(SaleOrderLine, lines).create(values), vals_list)

    def write(self, vals):
        return self._revision_orders_change(
            lambda lines, values: super(SaleOrderLine, lines).write(values), vals)

    def unlink(self):
        return self._revision_orders_change(lambda lines: super(SaleOrderLine, lines).unlink())

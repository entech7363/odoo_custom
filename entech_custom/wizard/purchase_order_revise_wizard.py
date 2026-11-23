from odoo import api, fields, models


class PurchaseOrderReviseWizard(models.TransientModel):
    _name = 'purchase.order.revise.wizard'
    _description = "Revise Purchase Order"

    order_id = fields.Many2one('purchase.order', required=True, ondelete='cascade')
    current_reference = fields.Char(related='order_id.revision_display_name', string="Current")
    new_reference = fields.Char(string="New Revision", compute='_compute_new_reference')
    has_changes = fields.Boolean(compute='_compute_new_reference')
    reason = fields.Text(string="Reason for Revision")
    send_email = fields.Boolean(string="Re-send to Vendor", default=True)

    @api.depends('order_id')
    def _compute_new_reference(self):
        for wizard in self:
            order = wizard.order_id
            wizard.new_reference = f"{order.name}/R{order.revision_number + 1}"
            wizard.has_changes = not order.revision_scope_hash \
                or order._revision_scope_hash() != order.revision_scope_hash

    def action_revise(self):
        self.ensure_one()
        order = self.order_id
        order._action_revise(self.reason)
        if self.send_email:
            return order.with_context(send_rfq=order.state in ('draft', 'sent')).action_rfq_send()
        return {'type': 'ir.actions.act_window_close'}

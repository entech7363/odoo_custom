import hashlib
import json

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# A revision is a new version of an order the vendor has already seen.
REVISABLE_STATES = ('sent', 'to_approve', 'purchase')


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    Quotation_number = fields.Char(string="Quotation Number")
    Quotation_date = fields.Date(string="Quotation Date")
    Order_Number = fields.Char(string="Our Ref")
    Order_Date = fields.Date(string="Order Date")
    Customer_Delivery = fields.Char(string="Place of Delivery")
    #Reference_Number = fields.Char(string="Reference Number")
    #Delivery_Type = fields.Char(string="Delivery Type")
    #Receipt_Number = fields.Char(string="Receipt Number")

    revision_number = fields.Integer(string="Revision No.", default=0, copy=False, readonly=True)
    revision_display_name = fields.Char(
        string="Revised Reference", compute='_compute_revision_display_name',
        help="Order reference with its revision, e.g. P00713/R2.")
    revision_scope_hash = fields.Char(copy=False, readonly=True)

    @api.depends('name', 'revision_number')
    def _compute_revision_display_name(self):
        for order in self:
            order.revision_display_name = (
                f"{order.name}/R{order.revision_number}" if order.revision_number else order.name)

    def _revision_scope_hash(self):
        """Fingerprint of what the vendor is committed to (product, qty, UoM, price, discount, taxes)."""
        self.ensure_one()
        lines = [
            [line.product_id.id, '%.6f' % line.product_qty, line.product_uom.id,
             '%.6f' % line.price_unit, '%.6f' % (line.discount or 0.0), sorted(line.taxes_id.ids)]
            for line in self.order_line.filtered(lambda l: not l.display_type).sorted(lambda l: (l.sequence, l.id))
        ]
        payload = json.dumps({'currency': self.currency_id.id, 'lines': lines}, sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()

    def _stamp_revision_scope(self):
        for order in self:
            order.revision_scope_hash = order._revision_scope_hash()

    @api.returns('mail.message', lambda value: value.id)
    def message_post(self, **kwargs):
        # The version first sent to the vendor is the baseline the next revision is compared to.
        if self.env.context.get('mark_rfq_as_sent'):
            self.filtered(lambda o: not o.revision_scope_hash)._stamp_revision_scope()
        return super().message_post(**kwargs)

    def button_confirm(self):
        res = super().button_confirm()
        self.filtered(lambda o: not o.revision_scope_hash)._stamp_revision_scope()
        return res

    def action_open_revise_wizard(self):
        self.ensure_one()
        if self.state not in REVISABLE_STATES:
            raise UserError(_("Only an RFQ that was sent or a confirmed purchase order can be revised."))
        return {
            'name': _("Revise %s", self.revision_display_name),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order.revise.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_id': self.id},
        }

    def _action_revise(self, reason=False):
        """Next revision (P00713 -> P00713/R1): one chatter entry per revision."""
        self.ensure_one()
        old = self.revision_number
        self.write({'revision_number': old + 1})
        self._stamp_revision_scope()
        body = Markup("<b>%s</b> %s &rarr; %s") % (_("Revision:"), old, old + 1)
        if reason:
            body += Markup("<br/>%s") % reason
        self.message_post(body=body, subtype_xmlid='mail.mt_note')

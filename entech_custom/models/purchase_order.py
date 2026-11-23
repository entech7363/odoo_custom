import hashlib
import json

from markupsafe import Markup

from odoo import _, api, fields, models

# Line edits in these states (the vendor has seen the order) raise the revision.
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

    def _revision_scope_hash(self):
        """Fingerprint of what the vendor is committed to (product, qty, UoM, price, discount, taxes)."""
        self.ensure_one()
        # Sorted by content, not id, so an unsaved form (new ids) hashes like the saved order.
        lines = sorted(
            [line.product_id.id or 0, '%.6f' % line.product_qty, line.product_uom.id or 0,
             '%.6f' % line.price_unit, '%.6f' % (line.discount or 0.0), sorted(line.taxes_id._origin.ids)]
            for line in self.order_line.filtered(lambda l: not l.display_type)
        )
        payload = json.dumps({'currency': self.currency_id._origin.id, 'lines': lines}, sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()

    @api.onchange('order_line', 'currency_id')
    def _onchange_lines_revision_number(self):
        """Show the next revision in the field while the lines are being edited, so the user
        sees it before saving and can still overwrite it."""
        for order in self:
            saved = order._origin
            if not saved or saved.state not in REVISABLE_STATES:
                continue
            base = saved.revision_number
            if order.revision_number not in (base, base + 1):
                continue  # typed by hand: leave it alone
            changed = order._revision_scope_hash() != saved._revision_scope_hash()
            order.revision_number = base + 1 if changed else base

    def write(self, vals):
        old_numbers = {order.id: order.revision_number for order in self}
        # Edits to the lines of an order the vendor has already seen make a new revision,
        # unless the revision number is being set by hand in the same save.
        auto = 'revision_number' not in vals and ('order_line' in vals or 'currency_id' in vals)
        before = {order.id: order._revision_scope_hash()
                  for order in self if auto and order.state in REVISABLE_STATES}
        res = super().write(vals)
        for order in self.filtered(lambda o: o.id in before and o.state in REVISABLE_STATES):
            if order._revision_scope_hash() != before[order.id]:
                super(PurchaseOrder, order).write({'revision_number': order.revision_number + 1})
        for order in self.filtered(lambda o: o.revision_number != old_numbers[o.id]):
            order._post_latest_revision_message(old_numbers[order.id])
        return res

    def _post_latest_revision_message(self, old_value):
        """The chatter keeps a single revision line, for the latest revision only."""
        self.ensure_one()
        self.sudo().revision_message_id.unlink()
        message = self.message_post(
            body=Markup("<b>%s</b> %s &rarr; %s") % (_("Revision:"), old_value, self.revision_number),
            subtype_xmlid='mail.mt_note',
        )
        self.with_context(tracking_disable=True).revision_message_id = message

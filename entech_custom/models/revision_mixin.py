import hashlib
import json

from markupsafe import Markup

from odoo import _, models

# Set while an order save handles the revision itself, so the line hooks do not count it twice.
REVISION_HANDLED = 'entech_revision_handled'


class EntechRevisionMixin(models.AbstractModel):
    """Automatic revision number for sale and purchase orders.

    Once the partner has seen the order (``_revision_states``), any change to what is committed
    (product, quantity, unit, price, discount, taxes, currency) raises the revision by one per save,
    whether the lines are edited in the form, added from the product catalog, or changed by code.
    The number can still be typed by hand.
    """
    _name = 'entech.revision.mixin'
    _description = "Order Revision Number"

    _revision_states = ()

    def _revision_line_values(self, line):
        """The committed values of one order line."""
        raise NotImplementedError()

    def _revision_lines(self):
        return self.order_line.filtered(lambda line: not line.display_type)

    def _revision_scope_hash(self):
        self.ensure_one()
        # Sorted by content, not id, so an unsaved form (new ids) hashes like the saved order.
        lines = sorted(self._revision_line_values(line) for line in self._revision_lines())
        payload = json.dumps({'currency': self.currency_id._origin.id, 'lines': lines}, sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()

    def _revision_onchange(self):
        """Show the next revision while the lines are edited, so it is seen before saving and can
        still be overwritten."""
        for order in self:
            saved = order._origin
            if not saved or saved.state not in self._revision_states:
                continue
            base = saved.revision_number
            if order.revision_number not in (base, base + 1):
                continue  # typed by hand: leave it alone
            changed = order._revision_scope_hash() != saved._revision_scope_hash()
            order.revision_number = base + 1 if changed else base

    def _revision_begin(self, auto=True):
        """State before a change: the revision numbers, and the scope of the orders that revise."""
        return {
            'numbers': {order.id: order.revision_number for order in self},
            'hashes': {order.id: order._revision_scope_hash()
                       for order in self if auto and order.state in self._revision_states},
        }

    def _revision_end(self, token):
        """After the change: raise the revision of the orders whose scope changed, and log it."""
        orders = self.exists()
        for order in orders:
            before = token['hashes'].get(order.id)
            if before and order.state in self._revision_states and order._revision_scope_hash() != before:
                order.with_context(**{REVISION_HANDLED: True}).write(
                    {'revision_number': order.revision_number + 1})
        for order in orders:
            old = token['numbers'].get(order.id)
            if old is not None and order.revision_number != old:
                order._post_latest_revision_message(old)

    def _revision_write(self, write, vals):
        """Wrap the order's write(): ``write`` is the parent implementation, bound to a recordset."""
        if self.env.context.get(REVISION_HANDLED):
            return write(self, vals)
        auto = 'revision_number' not in vals and ('order_line' in vals or 'currency_id' in vals)
        token = self._revision_begin(auto)
        records = self.with_context(**{REVISION_HANDLED: True}) if 'order_line' in vals else self
        res = write(records, vals)
        self._revision_end(token)
        return res

    def _post_latest_revision_message(self, old_value):
        """The chatter keeps a single revision line, for the latest revision only."""
        self.ensure_one()
        self._remove_revision_messages()
        message = self.message_post(
            body=Markup("<b>%s</b> %s &rarr; %s") % (_("Revision:"), old_value, self.revision_number),
            subtype_xmlid='mail.mt_note',
        )
        self.with_context(tracking_disable=True, **{REVISION_HANDLED: True}).revision_message_id = message

    def _remove_revision_messages(self):
        self.ensure_one()
        self.sudo().revision_message_id.unlink()


class EntechRevisionLineMixin(models.AbstractModel):
    """Lines created, edited or removed outside the order form (product catalog, other modules)
    revise their order too."""
    _name = 'entech.revision.line.mixin'
    _description = "Order Line Revision Hooks"

    def _revision_handled(self):
        return self.env.context.get(REVISION_HANDLED)

    def _revision_orders_create(self, create, vals_list):
        if self._revision_handled():
            return create(self, vals_list)
        order_ids = {vals['order_id'] for vals in vals_list if vals.get('order_id')}
        orders = self.env[self._fields['order_id'].comodel_name].browse(order_ids)
        token = orders._revision_begin()
        lines = create(self, vals_list)
        orders._revision_end(token)
        return lines

    def _revision_orders_change(self, method, *args):
        if self._revision_handled():
            return method(self, *args)
        orders = self.order_id
        token = orders._revision_begin()
        res = method(self, *args)
        orders._revision_end(token)
        return res

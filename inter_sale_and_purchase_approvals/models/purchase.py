import hashlib
import json

import pytz

from markupsafe import Markup, escape

from odoo import models, fields, api, _
from odoo.exceptions import ValidationError, UserError
from odoo.tools import float_compare

# States in which an order has already been through (or is going through) the
# approval chain, and where editing the lines therefore invalidates it.
REAPPROVAL_STATES = ('to_approve', 'purchase')
APPROVAL_ACTIVITY = 'inter_sale_and_purchase_approvals.mail_activity_po_approval'


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    state = fields.Selection(selection_add=
                             [('to_approve', 'To Approve'),
                              ('sent',)], ondelete={'to_approve': 'cascade'})
    show_approve_button = fields.Boolean(compute='_compute_show_approve_button')
    approval_step_sequence = fields.Integer(string='Approval Step Sequence', default=0)
    approval_history_ids = fields.One2many(
        'purchase.approval.history',
        'purchase_id'
    )
    approval_scope_hash = fields.Char(
        string='Approved Scope',
        copy=False, readonly=True,
        help="Fingerprint of the order lines as they stood when the order last "
             "entered or advanced through the approval chain. A mismatch means "
             "the order was edited and must be approved again.",
    )
    approval_revision = fields.Integer(
        string='Approval Round',
        default=0, copy=False, readonly=True,
        help="0 for the original approval. Incremented each time the order was "
             "edited after approval and sent back through the chain.",
    )

    approval_scope_snapshot = fields.Text(
        copy=False, readonly=True,
        help="Readable copy of the approved lines, used to describe what an edit changed.")
    approval_message_id = fields.Many2one(
        'mail.message', copy=False, readonly=True,
        help="Chatter message of the current approval round; later edits in the round are added to it.")

    @api.depends('state', 'user_id')
    def _compute_show_approve_button(self):
        for order in self:
            steps = self.env['approval.steps'].search([
                ('type', '=', 'purchase'),
                ('sequence', '=', order.approval_step_sequence),
                ('company_id', '=', order.company_id.id)
            ])
            user_ids = steps.mapped('user_id').ids
            is_admin = self.env.user.has_group('inter_sale_and_purchase_approvals.group_approval')
            order.show_approve_button = order.state == 'to_approve' and (self.env.uid in user_ids or is_admin)

    def _check_approval_step_sequence(self):
        approval_steps = self.env['approval.steps'].search([('type', '=', 'purchase')])

        company_step_map = {}
        for step in approval_steps:
            key = step.company_id.id
            company_sequences = company_step_map.setdefault(key, set())

            if step.sequence in company_sequences:
                raise ValidationError(
                    f"Duplicate sequence number '{step.sequence}' found in company '{step.company_id.name}' for purchase approval steps."
                )
            company_sequences.add(step.sequence)

    # ------------------------------------------------------------------
    # Chatter log
    # ------------------------------------------------------------------

    def _approval_chain_steps(self):
        """The steps this order goes through, following button_approve_po():
        start at the lowest step the amount reaches, then sequence + 1."""
        self.ensure_one()
        steps = self.env['approval.steps'].search([
            ('type', '=', 'purchase'),
            ('minimum_amount', '<=', self.amount_total),
            ('company_id', '=', self.company_id.id),
        ], order='sequence asc')
        chain = steps[:1]
        for step in steps[1:]:
            if step.sequence != chain[-1].sequence + 1:
                break
            chain += step
        return chain

    def _refresh_approval_activity(self):
        """Keep one approval activity on whoever has to sign next, and email them."""
        self.ensure_one()
        self.activity_unlink([APPROVAL_ACTIVITY])
        if self.state != 'to_approve':
            return
        step = self._approval_chain_steps().filtered(
            lambda s: s.sequence == self.approval_step_sequence)
        if step:
            # mail_activity_quick_update: no standard notification, our template is the only email.
            self.with_context(mail_activity_quick_update=True).activity_schedule(
                APPROVAL_ACTIVITY,
                user_id=step.user_id.id,
                summary=_("Approve %(order)s (step %(step)s)",
                          order=self.name, step=step.sequence))
            self._send_approval_mail(step.user_id)

    def _send_approval_mail(self, user):
        """Queue the approval request. A missing address never blocks the approval."""
        self.ensure_one()
        template = self.env.ref(
            'inter_sale_and_purchase_approvals.mail_template_po_approval',
            raise_if_not_found=False)
        if template and user.partner_id.email:
            template.with_context(
                approver_partner_id=user.partner_id.id,
                approver_name=user.name,
            ).send_mail(self.id)

    def _post_approval_status(self):
        """Log one note listing every step: who approved and who is pending."""
        self.ensure_one()
        self._refresh_approval_activity()
        signed = {h.sequence: h for h in self.env['purchase.approval.history'].search([
            ('purchase_id', '=', self.id),
            ('revision', '=', self.approval_revision),
        ])}
        qatar = pytz.timezone('Asia/Qatar')
        lines = []
        for step in self._approval_chain_steps():
            history = signed.get(step.sequence)
            if history:
                date = pytz.utc.localize(history.date).astimezone(qatar)
                status = _("Approved by %(user)s on %(date)s (Qatar time)",
                           user=history.user_id.name,
                           date=date.strftime('%d/%m/%Y %I:%M %p').upper())
            elif self.state != 'to_approve':
                status = _("Not required")
            elif step.sequence == self.approval_step_sequence:
                status = _("Pending (next to approve)")
            else:
                status = _("Pending")
            lines.append(Markup("<li>%s</li>") % _(
                "Step %(step)s - %(user)s: %(status)s",
                step=step.sequence, user=step.user_id.name, status=status))
        if not lines:
            return
        overall = _("Waiting for approval") if self.state == 'to_approve' else _("Fully approved")
        self._message_log(body=Markup("<p><b>%s</b></p><ul>%s</ul>") % (
            _("Approval status: %s", overall), Markup("").join(lines)))

    # ------------------------------------------------------------------
    # Re-approval
    # ------------------------------------------------------------------

    def _approval_scope_values(self):
        """Return the part of the order the approvers actually signed off on.

        Description text, sections and notes are deliberately excluded: only
        product, quantity, unit of measure, price, discount and taxes change
        what is being committed to.
        """
        self.ensure_one()
        lines = []
        real_lines = self.order_line.filtered(lambda l: not l.display_type)
        for line in real_lines.sorted(key=lambda l: (l.sequence, l.id)):
            lines.append([
                line.product_id.id,
                '%.6f' % (line.product_qty or 0.0),
                line.product_uom.id,
                '%.6f' % (line.price_unit or 0.0),
                '%.6f' % (line.discount or 0.0),
                sorted(line.taxes_id.ids),
            ])
        return {
            'currency': self.currency_id.id,
            'amount': '%.6f' % (self.amount_total or 0.0),
            'lines': lines,
        }

    def _approval_scope_hash(self):
        self.ensure_one()
        payload = json.dumps(self._approval_scope_values(), sort_keys=True, default=str)
        return hashlib.sha256(payload.encode('utf-8')).hexdigest()

    def _approval_scope_snapshot(self):
        self.ensure_one()
        lines = {}
        for line in self.order_line.filtered(lambda l: not l.display_type):
            lines[str(line.id)] = {
                'product': line.product_id.display_name or line.name or '',
                'qty': line.product_qty or 0.0,
                'uom': line.product_uom.name or '',
                'price': line.price_unit or 0.0,
                'discount': line.discount or 0.0,
                'taxes': ', '.join(sorted(line.taxes_id.mapped('name'))),
            }
        return json.dumps({'currency': self.currency_id.name, 'lines': lines})

    def _approval_change_summary(self, old_snapshot):
        """Describe the difference between the stored snapshot and the order as it is now."""
        self.ensure_one()
        if not old_snapshot:
            return [_("Order lines changed")]
        old = json.loads(old_snapshot)
        new = json.loads(self._approval_scope_snapshot())
        fmt = lambda v: ('%g' % v) if isinstance(v, float) else (v or '-')
        labels = [('qty', _("Quantity")), ('uom', _("Unit")), ('price', _("Price")),
                  ('discount', _("Discount %")), ('taxes', _("Taxes")), ('product', _("Product"))]
        changes = []
        for key, line in new['lines'].items():
            before = old['lines'].get(key)
            if not before:
                changes.append(_("Added %(product)s: %(qty)s %(uom)s at %(price)s",
                                 product=line['product'], qty=fmt(line['qty']), uom=line['uom'],
                                 price=fmt(line['price'])))
                continue
            diffs = ["%s %s → %s" % (label, fmt(before.get(k)), fmt(line[k]))
                     for k, label in labels if before.get(k) != line[k]]
            if diffs:
                changes.append("%s: %s" % (line['product'], ", ".join(diffs)))
        for key, line in old['lines'].items():
            if key not in new['lines']:
                changes.append(_("Removed %s", line['product']))
        if old.get('currency') != new.get('currency'):
            changes.append(_("Currency %(old)s → %(new)s", old=old.get('currency'), new=new.get('currency')))
        return changes or [_("Order lines changed")]

    def _approval_change_entry(self, old_snapshot):
        """One timestamped bullet: '23/11/2026 11:13 - User: what changed'."""
        stamp = fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime('%d/%m/%Y %H:%M')
        changes = self._approval_change_summary(old_snapshot)
        return Markup("<li>%s – %s: %s</li>") % (
            stamp, self.env.user.name, Markup("; ").join(escape(c) for c in changes))

    def _append_to_approval_message(self, entry):
        """Add an edit to the round's chatter message instead of posting a new one."""
        message = self.approval_message_id.sudo()
        body = str(message.body or '')
        pos = body.rfind('</ul>')
        if pos == -1:
            return False
        # The stored body is already sanitized HTML: wrap both halves, or they get escaped.
        message.write({'body': Markup(body[:pos]) + entry + Markup(body[pos:])})
        return True

    def _stamp_approval_scope(self):
        """Record the current scope as the one that has been approved."""
        for order in self:
            order.with_context(skip_po_reapproval=True).write({
                'approval_scope_hash': order._approval_scope_hash(),
            })

    def _reapproval_pending(self):
        """True while this order carries edits the approvers have not signed yet.

        purchase_stock updates the receipt from inside its own write(), before
        this module can revert the state, so it must be told to hold off. The
        edited values are already written by then, which is what lets the
        fingerprint comparison here decide.
        """
        self.ensure_one()
        if self.env.context.get('po_force_picking_sync'):
            return False
        if not self.approval_scope_hash:
            return False
        if self.state not in REAPPROVAL_STATES:
            return False
        if not self.company_id.po_reapproval_enabled:
            return False
        return self._approval_scope_hash() != self.approval_scope_hash

    def _sync_deferred_pickings(self):
        """Apply the line changes to the receipt, once the order is confirmed.

        Validated receipts are untouched: Odoo only ever adjusts pickings that
        are neither done nor cancelled.
        """
        self.ensure_one()
        if self.state != 'purchase':
            return
        lines = self.order_line.filtered(lambda l: not l.display_type)
        if lines and hasattr(lines, '_create_or_update_picking'):
            lines.with_context(po_force_picking_sync=True)._create_or_update_picking()

    def _restart_approval(self):
        """Archive the signatures given so far and send the order back to step one."""
        self.ensure_one()
        new_hash = self._approval_scope_hash()
        entry = self._approval_change_entry(self.approval_scope_snapshot)
        steps = self.env['approval.steps'].search([
            ('type', '=', 'purchase'),
            ('minimum_amount', '<=', self.amount_total),
            ('company_id', '=', self.company_id.id),
        ], order='sequence asc')

        if not steps:
            # The revised amount no longer reaches any threshold, so this order
            # needs no approval at all. Accept the new scope silently.
            self._stamp_approval_scope()
            # Nothing to approve, so the receipt update that was held back
            # during write() has to be applied now.
            self._sync_deferred_pickings()
            return

        self.approval_history_ids.with_context(skip_po_reapproval=True).write({'active': False})
        revision = self.approval_revision + 1
        self.with_context(skip_po_reapproval=True).write({
            'state': 'to_approve',
            'approval_step_sequence': min(steps.mapped('sequence')),
            'approval_scope_hash': new_hash,
            'approval_revision': revision,
        })
        message = self.message_post(body=Markup("<p>%s</p><p><b>%s</b></p><ul>%s</ul>") % (
            _("Order lines were changed after approval. The approval chain has been "
              "restarted from the first step (round %s); previous signatures have been "
              "archived. The receipt keeps the previously approved quantities until "
              "the chain completes.", revision),
            _("Changes:"), entry,
        ))
        self.with_context(skip_po_reapproval=True).approval_message_id = message
        self._post_approval_status()

    def _update_pending_approval(self):
        """Edit of an order still waiting for its first signature in this round.

        Nobody has signed the current version yet, so restarting the chain would only
        add another round and another chatter message. Record the new scope and add
        the edit, timestamped, to the round's message.
        """
        self.ensure_one()
        entry = self._approval_change_entry(self.approval_scope_snapshot)
        self.with_context(skip_po_reapproval=True).write({'approval_scope_hash': self._approval_scope_hash()})
        if self.approval_message_id and self._append_to_approval_message(entry):
            return
        message = self.message_post(body=Markup("<p>%s</p><p><b>%s</b></p><ul>%s</ul>") % (
            _("Order lines were changed while the order is waiting for approval."),
            _("Changes:"), entry,
        ))
        self.with_context(skip_po_reapproval=True).approval_message_id = message

    def _ensure_approval_baseline(self):
        """Bring an order under the re-approval rule however it got confirmed.

        button_confirm() and button_approve_po() stamp the scope themselves, but
        an order can reach 'purchase' or 'to_approve' by other routes -- a data
        import, a direct state write, another module's flow -- and _check_reapproval()
        treats an unstamped order as exempt for good. Stamping on arrival closes
        that gap; it re-approves nothing, it only records the starting point.
        """
        for order in self:
            if order.approval_scope_hash:
                continue
            if order.state not in REAPPROVAL_STATES:
                continue
            order._stamp_approval_scope()

    def _check_reapproval(self):
        if self.env.context.get('skip_po_reapproval'):
            return
        for order in self:
            if not order.approval_scope_hash:
                # No baseline to compare against. _ensure_approval_baseline()
                # runs before every edit, so this is only reachable for orders
                # outside the flow (draft, sent, cancelled).
                continue
            if order.state not in REAPPROVAL_STATES:
                continue
            if not order.company_id.po_reapproval_enabled:
                continue
            if order._approval_scope_hash() == order.approval_scope_hash:
                continue
            signed = order.approval_history_ids.filtered(
                lambda h: h.revision == order.approval_revision)
            if order.state == 'to_approve' and not signed:
                order._update_pending_approval()
            else:
                order._restart_approval()

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        if not self.env.context.get('skip_po_reapproval'):
            orders._ensure_approval_baseline()
        return orders

    def write(self, vals):
        if not self.env.context.get('skip_po_reapproval'):
            # Before the edit: an order that is already in the flow but carries
            # no baseline gets stamped with its CURRENT scope, so the edit about
            # to be applied is measured against what the approvers actually saw.
            self._ensure_approval_baseline()
        res = super().write(vals)
        if 'approval_scope_hash' in vals and 'approval_scope_snapshot' not in vals:
            # Every approved fingerprint gets a readable copy, so the next edit can be described.
            for order in self:
                order.with_context(skip_po_reapproval=True).write(
                    {'approval_scope_snapshot': order._approval_scope_snapshot()})
        if not self.env.context.get('skip_po_reapproval'):
            # After the edit: catches an order that has just arrived in the flow.
            self._ensure_approval_baseline()
        self._check_reapproval()
        return res

    # ------------------------------------------------------------------
    # Approval flow
    # ------------------------------------------------------------------

    def button_confirm(self):
        self._check_approval_step_sequence()
        # A (re)confirmation starts a new approval cycle: later edits must not be added
        # to the chatter message of a cycle that ended with a cancel / reset to draft.
        self.with_context(skip_po_reapproval=True).write({'approval_message_id': False})
        for order in self:
            steps = self.env['approval.steps'].search([
                ('type', '=', 'purchase'),
                ('minimum_amount', '<=', order.amount_total), ('company_id', '=', order.company_id.id)
            ], order='sequence asc')

            if steps:

                first_sequence = min(steps.mapped('sequence'))
                order.with_context(skip_po_reapproval=True).write({
                    'state': 'to_approve',
                    'approval_step_sequence': first_sequence,
                    'approval_scope_hash': order._approval_scope_hash(),
                })
                order._post_approval_status()
            else:
                super(PurchaseOrder, order).button_confirm()
                # Stamp it anyway: if the order is later edited above a
                # threshold, that edit must pull it into the chain.
                order._stamp_approval_scope()
        return True

    def button_approve_po(self):
        for order in self:

            # ✅ Get current step
            step = self.env['approval.steps'].search([
                ('type', '=', 'purchase'),
                ('sequence', '=', order.approval_step_sequence),
                ('company_id', '=', order.company_id.id)
            ], limit=1)

            # ✅ Prevent duplicate history (within the current approval round)
            if step:
                existing = self.env['purchase.approval.history'].search([
                    ('purchase_id', '=', order.id),
                    ('sequence', '=', step.sequence),
                    ('revision', '=', order.approval_revision)
                ], limit=1)

                if not existing:
                    self.env['purchase.approval.history'].create({
                        'purchase_id': order.id,
                        'step_id': step.id,
                        'user_id': self.env.user.id,
                        'sequence': step.sequence,
                        'revision': order.approval_revision,
                        'date': fields.Datetime.now(),
                    })

            # ✅ Admin bypass logic (DO NOT return)
            is_admin = self.env.user.has_group(
                'inter_sale_and_purchase_approvals.group_approval'
            )

            if is_admin:
                super(PurchaseOrder, order).button_approve()
                order._stamp_approval_scope()
                order._sync_deferred_pickings()
                order._post_approval_status()
                continue

            # ✅ Next step logic
            next_sequence = order.approval_step_sequence + 1

            next_steps = self.env['approval.steps'].search([
                ('type', '=', 'purchase'),
                ('sequence', '=', next_sequence),
                ('minimum_amount', '<=', order.amount_total),
                ('company_id', '=', order.company_id.id)
            ])

            if next_steps:
                order.with_context(skip_po_reapproval=True).write({
                    'state': 'to_approve',
                    'approval_step_sequence': next_sequence,
                    'approval_scope_hash': order._approval_scope_hash(),
                })
            else:
                order.with_context(skip_po_reapproval=True).write({'state': 'purchase'})
                super(PurchaseOrder, order).button_approve()
                order._stamp_approval_scope()
                order._sync_deferred_pickings()

            order._post_approval_status()

    def button_cancel(self):
        self.write({'state': 'cancel'})
        self.activity_unlink([APPROVAL_ACTIVITY])


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('skip_po_reapproval'):
            order_ids = {v['order_id'] for v in vals_list if v.get('order_id')}
            self.env['purchase.order'].browse(order_ids)._ensure_approval_baseline()
        lines = super().create(vals_list)
        lines.order_id._check_reapproval()
        return lines

    def write(self, vals):
        if not self.env.context.get('skip_po_reapproval'):
            self.order_id._ensure_approval_baseline()
        res = super().write(vals)
        self.order_id._check_reapproval()
        return res

    def unlink(self):
        orders = self.order_id
        if not self.env.context.get('skip_po_reapproval'):
            orders._ensure_approval_baseline()
        res = super().unlink()
        orders.exists()._check_reapproval()
        return res

    def _create_or_update_picking(self):
        """Hold the receipt at the approved quantities.

        purchase_stock calls this from its own write() while the order is still
        'purchase', which would otherwise let the warehouse receive a quantity
        nobody has approved. Lines whose order is heading back into the approval
        chain are skipped here and synced again from button_approve_po().
        """
        deferred = self.filtered(lambda l: l.order_id._reapproval_pending())
        # Odoo normally raises this during the edit. Deferring the picking update
        # must not defer the error too, or an approver would be the one to hit it.
        for line in deferred:
            if line.product_id and line.product_id.type == 'consu':
                rounding = line.product_uom.rounding
                if float_compare(line.product_qty, line.qty_received, precision_rounding=rounding) < 0:
                    raise UserError(_(
                        'You cannot decrease the ordered quantity below the received quantity.\n'
                        'Create a return first.'))
        remaining = self - deferred
        if remaining:
            return super(PurchaseOrderLine, remaining)._create_or_update_picking()
        return None

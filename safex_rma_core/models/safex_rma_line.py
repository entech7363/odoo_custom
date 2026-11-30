import re

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.safex_warranty_core.models.stock_lot import WARRANTY_CLASSIFICATION

from .safex_rma import SAFEX_USER_DOMAIN

# The device is still with (or on its way to) SafeX: it cannot be put on another RMA.
OPEN_RMA_STATES = ('draft', 'submitted', 'received', 'inspection', 'processing')

LINE_STATES = [
    ('draft', "Draft"),
    ('inspected', "Inspected"),
    ('quoted', "Quoted"),
    ('po_pending', "PO Pending"),
    ('in_repair', "In Repair"),
    ('qc_testing', "QC Testing"),
    ('ready', "Ready"),
    ('rejected', "Rejected / Return As-Is"),
]

# Third-party (non-SafeX) devices: never under SafeX warranty, always charged.
THIRD_PARTY_CLASSIFICATION = 'out_of_warranty'
THIRD_PARTY_FIELDS = ('tp_brand_id', 'tp_model', 'tp_serial', 'tp_imei')


def normalize_serial(serial):
    """Serial number compared ignoring case, spaces and separators ("ab-12 34" = "AB1234")."""
    return re.sub(r'[\s\-_./]', '', serial or '').upper()


CHARGEABLE_CLASSIFICATIONS = ('out_of_warranty', 'warranty_rejected', 'physical_damage', 'replacement_recommended')

ACCESSORIES = ['charger', 'dock', 'battery', 'screwdriver', 'cable', 'box']

TEST_RESULTS = [
    ('pending', "Pending"),
    ('passed', "Passed"),
    ('failed', "Failed"),
]


class SafexRmaLine(models.Model):
    """One device (serial number) inside an RMA."""
    _name = 'safex.rma.line'
    _description = "SafeX RMA Device"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'rma_id desc, sequence, id'
    _check_company_auto = True

    rma_id = fields.Many2one('safex.rma', string="RMA", required=True, ondelete='cascade', index=True)
    rma_state = fields.Selection(related='rma_id.state', string="RMA Status")
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one(related='rma_id.company_id', store=True, index=True)
    partner_id = fields.Many2one(related='rma_id.partner_id', store=True, index=True, string="Dealer")
    state = fields.Selection(LINE_STATES, default='draft', required=True, tracking=True, copy=False, index=True)
    # Notebook tab opened on the form: the one to fill in at the device's current stage.
    safex_stage_page = fields.Char(compute='_compute_safex_stage_page')

    # Device identity
    # CR-01: each SafeX company has its own serial record of a device: the RMA's company's one.
    # Empty for a third-party device (Option 1: nothing is created in Inventory for it).
    lot_id = fields.Many2one('stock.lot', string="Serial Number", index=True, check_company=True)
    # Third-party (non-SafeX) device: identified by the brand, model and serial typed on the RMA, without
    # verification; always out of warranty and chargeable.
    # default=False: always in the create values, so the device identity check runs on every new device.
    is_third_party = fields.Boolean(
        string="Third-Party Device", default=False, tracking=True,
        help="Not a SafeX device: identified by its brand, model and serial number as typed, without "
             "verification. Always out of warranty: the repair is chargeable.")
    tp_brand_id = fields.Many2one('safex.device.brand', string="Brand", tracking=True)
    tp_model = fields.Char(string="Model", tracking=True)
    tp_serial = fields.Char(string="Third-Party Serial Number", tracking=True)
    tp_imei = fields.Char(string="Third-Party IMEI")
    tp_serial_key = fields.Char(compute='_compute_tp_serial_key', store=True, index=True)
    # SafeX or third-party: what the documents, emails and portal print for the device.
    device_model = fields.Char(string="Device", compute='_compute_device_identity', store=True)
    device_serial = fields.Char(string="Device Serial No.", compute='_compute_device_identity', store=True,
                                index='trigram')
    # CR-04: who the device was last sold to outside SafeX, when it was put on the RMA (stored: the
    # situation at RMA time). Any device can be on an RMA of any dealer; the others are only flagged.
    channel_distributor_id = fields.Many2one(
        'res.partner', string="Channel Distributor", compute='_compute_channel_distributor', store=True,
        readonly=True, help="Dealer (commercial partner) of the device's latest sale outside SafeX.")
    sold_through_other_dealer = fields.Boolean(
        compute='_compute_channel_status', store=True,
        help="The device was last sold through another dealer than this RMA's dealer.")
    channel_status = fields.Selection([
        ('own', "Sold to this dealer"),
        ('other_dealer', "Sold through another dealer"),
        ('not_sold', "Not sold to a dealer"),
    ], string="Sales Channel", compute='_compute_channel_status', store=True)
    product_id = fields.Many2one(related='lot_id.product_id', store=True, string="Device Model")
    imei_1 = fields.Char(string="IMEI 1", compute='_compute_imei_1', search='_search_imei_1')
    imei_2 = fields.Char(related='lot_id.imei_2', string="IMEI 2")
    end_customer_name = fields.Char(string="Customer Name")
    end_customer_company = fields.Char(string="Customer Company")
    complaint_description = fields.Text(string="Complaint", required=True)
    complaint_photo_ids = fields.Many2many(
        'ir.attachment', 'safex_rma_line_complaint_photo_rel', 'line_id', 'attachment_id',
        string="Complaint Photos", help="Optional: photos may also be sent by email.")

    # Accessories: declared by dealer vs received by SafeX (DES00107)
    acc_declared_charger = fields.Boolean(string="Charger")
    acc_declared_dock = fields.Boolean(string="Docking Station")
    acc_declared_battery = fields.Boolean(string="Battery")
    acc_declared_screwdriver = fields.Boolean(string="Screwdriver")
    acc_declared_cable = fields.Boolean(string="Cable")
    acc_declared_box = fields.Boolean(string="With Box")
    acc_declared_other = fields.Char(string="Other (Declared)")
    # Serial numbers of the declared battery / docking station, entered by the dealer on the portal (CR-03).
    acc_declared_battery_sno = fields.Char(string="Battery Serial No.")
    acc_declared_dock_sno = fields.Char(string="Docking Station Serial No.")
    acc_received_charger = fields.Boolean(string="Charger Received")
    acc_received_dock = fields.Boolean(string="Docking Station Received")
    acc_received_battery = fields.Boolean(string="Battery Received")
    acc_received_screwdriver = fields.Boolean(string="Screwdriver Received")
    acc_received_cable = fields.Boolean(string="Cable Received")
    acc_received_box = fields.Boolean(string="Box Received")
    acc_received_other = fields.Char(string="Other (Received)")
    accessory_discrepancy = fields.Boolean(compute='_compute_accessory_discrepancy', store=True)
    accessory_notes = fields.Text()
    is_unexpected_device = fields.Boolean(
        string="Unexpected Device", help="Found in the carton but not declared on the RMA.")
    not_received = fields.Boolean(
        string="Not Received", tracking=True, copy=False,
        help="Declared by the dealer but not found in the carton. The device is left out of the inspection, "
             "repair and dispatch of this RMA and reported to the dealer as a discrepancy.")

    # Physical inspection (DES00108)
    physical_inspector_id = fields.Many2one('res.users', string="Inspector", copy=False, domain=SAFEX_USER_DOMAIN)
    physical_inspection_date = fields.Datetime(copy=False)
    # Configurable checklist: RMA & Repairs > Configuration > Inspection Checklist
    inspection_line_ids = fields.One2many(
        'safex.rma.line.inspection', 'rma_line_id', string="Inspection Checklist", copy=False)
    physical_inspection_notes = fields.Text()
    inspection_photo_ids = fields.Many2many(
        'ir.attachment', 'safex_rma_line_inspection_photo_rel', 'line_id', 'attachment_id',
        string="Inspection Photos")
    physical_damage_suspected = fields.Boolean(
        compute='_compute_physical_damage_suspected', store=True,
        help="A checklist option flagged 'Damage - Photo Required' was chosen.")

    # Repeat device (snapshot taken when the serial is selected)
    is_repeat_device = fields.Boolean(compute='_compute_repeat_device_info', store=True)
    last_repair_date = fields.Date(compute='_compute_repeat_device_info', store=True, string="Previous Repair Date")
    last_rma_number = fields.Char(compute='_compute_repeat_device_info', store=True, string="Previous RMA")
    repeat_repair_warning = fields.Char(compute='_compute_repeat_repair_warning')

    # Warranty (internal only)
    dealer_warranty_expiry = fields.Date(
        compute='_compute_warranty_info', groups='base.group_user', string="Dealer Warranty Expiry")
    factory_warranty_expiry = fields.Date(
        compute='_compute_warranty_info', groups='base.group_user', string="Factory Warranty Expiry")
    under_dealer_warranty = fields.Boolean(compute='_compute_warranty_info', groups='base.group_user')

    # Technical inspection & warranty decision (DES00109, DES00110)
    technician_id = fields.Many2one('res.users', string="Technician", tracking=True, domain=SAFEX_USER_DOMAIN)
    diagnostic_date = fields.Datetime(tracking=True, copy=False)
    diagnostic_hours = fields.Float(default=1.0)
    # Configurable: RMA & Repairs > Configuration > Fault Categories (CR-10)
    fault_category_ids = fields.Many2many(
        'safex.fault.category', 'safex_rma_line_fault_category_rel', 'line_id', 'category_id',
        string="Fault Categories")
    warranty_classification = fields.Selection(WARRANTY_CLASSIFICATION, tracking=True)
    is_manufacturing_defect = fields.Boolean(
        tracking=True,
        help="Genuine manufacturing defect: return shipping is borne by the factory, "
             "even outside the warranty period.")
    is_chargeable = fields.Boolean(compute='_compute_is_chargeable', store=True)
    warranty_decision_notes = fields.Text()
    internal_tech_notes = fields.Text(string="Internal Engineering Notes", groups='base.group_user')
    dealer_facing_report = fields.Text(string="Dealer Diagnostic Report", tracking=True)

    # Repair execution (DES00111)
    part_line_ids = fields.One2many('safex.rma.line.part', 'rma_line_id', string="Spare Parts", copy=False)
    repair_date = fields.Date(tracking=True, copy=False)
    repair_work_done = fields.Text(tracking=True)
    repair_notes = fields.Text(groups='base.group_user')

    # Final test & quality check (DES00113)
    final_test_result = fields.Selection(TEST_RESULTS, default='pending', tracking=True, copy=False)
    final_test_notes = fields.Text()
    quality_check = fields.Selection(TEST_RESULTS, default='pending', tracking=True, copy=False)
    quality_check_user_id = fields.Many2one(
        'res.users', string="Quality Checked By", copy=False, domain=SAFEX_USER_DOMAIN)
    quality_check_date = fields.Datetime(copy=False)

    rejection_reason = fields.Text(tracking=True, copy=False)

    @api.depends('state', 'rma_id.state')
    def _compute_safex_stage_page(self):
        pages = {
            'inspected': 'technical',
            'quoted': 'technical',
            'po_pending': 'technical',
            'in_repair': 'repair',
            'qc_testing': 'qc',
            'ready': 'qc',
            'rejected': 'qc',
        }
        for line in self:
            if line.state == 'draft':
                # Before the parcel arrives: the accessories declared; once received: the physical inspection.
                line.safex_stage_page = 'physical' if line.rma_id.state in ('received', 'inspection') \
                    else 'accessories'
            else:
                line.safex_stage_page = pages.get(line.state, 'accessories')

    @api.depends('rma_id.name', 'device_model', 'device_serial')
    def _compute_display_name(self):
        for line in self:
            line.display_name = f"{line.rma_id.name or ''} - {line.device_model or ''} [{line.device_serial or ''}]"

    @api.depends('tp_serial')
    def _compute_tp_serial_key(self):
        for line in self:
            line.tp_serial_key = normalize_serial(line.tp_serial) or False

    @api.depends('is_third_party', 'lot_id.name', 'product_id.name', 'tp_brand_id.name', 'tp_model', 'tp_serial')
    def _compute_device_identity(self):
        for line in self:
            if line.is_third_party:
                name = " ".join(part for part in (line.tp_brand_id.name, line.tp_model) if part)
                line.device_model = self.env._("%s (Third-Party)", name) if name else self.env._("Third-Party Device")
                line.device_serial = (line.tp_serial or '').strip() or False
            else:
                line.device_model = line.product_id.name or False
                line.device_serial = line.lot_id.name or False

    @api.depends('is_third_party', 'lot_id.imei_1', 'tp_imei')
    def _compute_imei_1(self):
        for line in self:
            line.imei_1 = line.tp_imei if line.is_third_party else line.lot_id.imei_1

    def _search_imei_1(self, operator, value):
        return ['|', ('lot_id.imei_1', operator, value), ('tp_imei', operator, value)]

    @api.depends(*[f'acc_declared_{acc}' for acc in ACCESSORIES], *[f'acc_received_{acc}' for acc in ACCESSORIES],
                 'acc_declared_other', 'acc_received_other')
    def _compute_accessory_discrepancy(self):
        for line in self:
            missing = any(line[f'acc_declared_{acc}'] and not line[f'acc_received_{acc}'] for acc in ACCESSORIES)
            line.accessory_discrepancy = missing or bool(line.acc_declared_other and not line.acc_received_other)

    @api.depends('inspection_line_ids.option_id.requires_photo')
    def _compute_physical_damage_suspected(self):
        for line in self:
            line.physical_damage_suspected = any(line.inspection_line_ids.option_id.mapped('requires_photo'))

    @api.depends('lot_id')
    def _compute_channel_distributor(self):
        for line in self:
            line.channel_distributor_id = line.lot_id._safex_channel_distributor() if line.lot_id else False

    @api.depends('channel_distributor_id', 'rma_id.partner_id.commercial_partner_id', 'lot_id')
    def _compute_channel_status(self):
        for line in self:
            distributor = line.channel_distributor_id
            dealer = line.rma_id.partner_id.commercial_partner_id
            line.sold_through_other_dealer = bool(distributor and distributor != dealer)
            if not line.lot_id:
                line.channel_status = False
            elif not distributor:
                line.channel_status = 'not_sold'
            else:
                line.channel_status = 'other_dealer' if line.sold_through_other_dealer else 'own'

    def _safex_log_other_dealer_devices(self):
        """CR-04: note on the RMA when a device sold through another dealer is put on it (on the portal,
        the dealer confirmed it: context safex_portal_other_dealer_confirmed = lot ids)."""
        confirmed = set(self.env.context.get('safex_portal_other_dealer_confirmed') or ())
        for line in self.filtered('sold_through_other_dealer'):
            # The other dealer may belong to another company than the user's.
            values = {'serial': line.lot_id.name, 'distributor': line.channel_distributor_id.sudo().display_name,
                      'dealer': line.rma_id.partner_id.commercial_partner_id.sudo().display_name}
            if confirmed & set(line.lot_id._safex_device_lots().ids):
                body = self.env._("Dealer confirmed Proceed to RMA for SN %(serial)s (sold through %(distributor)s).",
                                  **values)
            else:
                body = self.env._("SN %(serial)s was sold through %(distributor)s, not through %(dealer)s.", **values)
            line.rma_id.message_post(body=body, subtype_xmlid='mail.mt_note')

    @api.depends('lot_id', 'is_third_party', 'tp_serial_key')
    def _compute_repeat_device_info(self):
        # CR-01: a device serviced under its serial record of another SafeX company is a repeat device too.
        for line in self:
            if line.is_third_party:
                # Third-party devices have no serial record: their earlier repairs are found on the RMAs.
                previous = line.browse()
                if line.tp_serial_key:
                    previous = self.sudo().search([
                        ('is_third_party', '=', True),
                        ('tp_serial_key', '=', line.tp_serial_key),
                        ('state', '=', 'ready'),
                        ('id', '!=', line._origin.id or 0),
                    ]).sorted(lambda other: (other.repair_date or fields.Date.to_date('1900-01-01'), other.id))[-1:]
                line.last_repair_date = previous.repair_date
                line.last_rma_number = previous.rma_id.name or False
                line.is_repeat_device = bool(previous)
                continue
            lots = line.lot_id._safex_device_lots().filtered(lambda lot: lot.last_repair_date or lot.last_rma_number)
            lot = lots.sorted(lambda lot: (lot.last_repair_date or fields.Date.to_date('1900-01-01'), lot.id))[-1:]
            line.last_repair_date = lot.last_repair_date
            line.last_rma_number = lot.last_rma_number
            line.is_repeat_device = bool(lot.last_repair_date or lot.last_rma_number)

    @api.depends('is_repeat_device', 'last_repair_date', 'last_rma_number')
    def _compute_repeat_repair_warning(self):
        for line in self:
            if line.is_repeat_device:
                line.repeat_repair_warning = self.env._(
                    "Warning: this device was previously serviced on %(date)s under %(rma)s",
                    date=line.last_repair_date or '-', rma=line.last_rma_number or '-')
            else:
                line.repeat_repair_warning = False

    @api.depends('lot_id')
    def _compute_warranty_info(self):
        for line in self:
            lot = line.lot_id.sudo()
            line.dealer_warranty_expiry = lot.dealer_warranty_expiry
            line.factory_warranty_expiry = lot.factory_warranty_expiry
            line.under_dealer_warranty = bool(lot) and lot._is_under_dealer_warranty()

    @api.depends('warranty_classification', 'is_manufacturing_defect', 'is_third_party')
    def _compute_is_chargeable(self):
        # CR-08: a manufacturing defect is never charged (0.00 quotation line, like Under Warranty),
        # whatever its warranty classification. A third-party device is always charged.
        for line in self:
            line.is_chargeable = line.is_third_party or (
                line.warranty_classification in CHARGEABLE_CLASSIFICATIONS and not line.is_manufacturing_defect)

    @api.model
    def _prepare_third_party_vals(self, vals):
        """Keep a device either SafeX (serial record) or third-party (typed details), never both."""
        if 'is_third_party' not in vals:
            return vals
        vals = dict(vals)
        if vals['is_third_party']:
            vals['lot_id'] = False
            vals['is_manufacturing_defect'] = False
        else:
            vals.update(dict.fromkeys(THIRD_PARTY_FIELDS, False))
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._prepare_third_party_vals(vals) for vals in vals_list]
        # A device sold by another SafeX company (e.g. SafeX UK) is put on the RMA with its serial record
        # of the RMA's company (e.g. SafeX Qatar, which handles all the RMAs), created if needed.
        for vals in vals_list:
            if vals.get('lot_id') and vals.get('rma_id'):
                lot = self.env['stock.lot'].sudo().browse(vals['lot_id'])
                company = self.env['safex.rma'].browse(vals['rma_id']).company_id
                if lot.company_id and company and lot.company_id != company and lot._safex_is_safex_lot():
                    vals['lot_id'] = lot._safex_lot_for_company(company).id
        lines = super().create(vals_list)
        lines._sync_inspection_lines()
        # Draft RMAs log these devices at submission; devices added to a submitted RMA are logged now.
        lines.filtered(lambda line: line.rma_id.state != 'draft')._safex_log_other_dealer_devices()
        return lines

    def write(self, vals):
        if 'is_third_party' in vals:
            changed = self.filtered(lambda line: line.is_third_party != bool(vals['is_third_party']))
            locked = changed.filtered(lambda line: line.state != 'draft')
            if locked:
                raise UserError(self.env._(
                    "%s: a device can only be switched between SafeX and third-party before its physical "
                    "inspection is validated.", ", ".join(locked.mapped('display_name'))))
            vals = self._prepare_third_party_vals(vals)
        res = super().write(vals)
        if vals.get('lot_id'):
            self.filtered(lambda line: line.rma_id.state != 'draft')._safex_log_other_dealer_devices()
        return res

    @api.constrains('is_third_party', 'lot_id', 'tp_brand_id', 'tp_model', 'tp_serial')
    def _check_device_identity(self):
        for line in self:
            if not line.is_third_party:
                if not line.lot_id:
                    raise ValidationError(self.env._(
                        "Select the serial number of the device, or tick Third-Party Device."))
                continue
            missing = [line._fields[name].string for name in ('tp_brand_id', 'tp_model', 'tp_serial')
                       if not (line[name].strip() if isinstance(line[name], str) else line[name])]
            if missing:
                raise ValidationError(self.env._(
                    "Third-party device: fill in %s.", ", ".join(missing)))

    @api.constrains('is_third_party', 'warranty_classification')
    def _check_third_party_classification(self):
        for line in self.filtered('is_third_party'):
            if line.warranty_classification not in (False, THIRD_PARTY_CLASSIFICATION):
                raise ValidationError(self.env._(
                    "%s is a third-party device: it is always Out of Warranty.", line.display_name))

    @api.constrains('not_received')
    def _check_not_received(self):
        for line in self.filtered('not_received'):
            if line.state != 'draft':
                raise ValidationError(self.env._(
                    "%s has already been inspected: it cannot be marked as Not Received.", line.display_name))
            if line.is_unexpected_device:
                raise ValidationError(self.env._(
                    "%s cannot be both an Unexpected Device and Not Received.", line.display_name))

    @api.constrains('lot_id', 'rma_id', 'not_received', 'is_third_party', 'tp_serial')
    def _check_open_rma_duplicates(self):
        """A device can be on only one open RMA, and only once per RMA (rejected and not received
        devices excluded: the dealer may send a device that never arrived on a new RMA). CR-01: the
        serial records of the same device in the other SafeX companies are the same device."""
        self._check_open_rma_third_party_duplicates()
        lines = self.filtered(lambda line: line.lot_id and line.state != 'rejected' and not line.not_received
                              and line.rma_id.state in OPEN_RMA_STATES)
        if not lines:
            return
        devices = {line: line.lot_id._safex_device_lots() for line in lines}
        all_lots = self.env['stock.lot'].sudo().browse()
        for device in devices.values():
            all_lots |= device
        others = self.sudo().search([
            ('lot_id', 'in', all_lots.ids),
            ('state', '!=', 'rejected'),
            ('not_received', '=', False),
            ('rma_id.state', 'in', OPEN_RMA_STATES),
        ])
        for line in lines:
            device = devices[line]
            clash = others.filtered(lambda other: other.lot_id in device and other.id != line.id)[:1]
            if not clash:
                continue
            if clash.rma_id == line.rma_id:
                raise ValidationError(self.env._(
                    "Serial %(serial)s is entered twice on %(rma)s.",
                    serial=line.lot_id.name, rma=line.rma_id.name))
            raise ValidationError(self.env._(
                "Serial %(serial)s is already on open RMA %(rma)s.",
                serial=line.lot_id.name, rma=clash.rma_id.name))

    def _check_open_rma_third_party_duplicates(self):
        """Same rule for third-party devices, on their serial number typed in any format."""
        lines = self.filtered(lambda line: line.is_third_party and line.tp_serial_key and line.state != 'rejected'
                              and not line.not_received and line.rma_id.state in OPEN_RMA_STATES)
        if not lines:
            return
        others = self.sudo().search([
            ('is_third_party', '=', True),
            ('tp_serial_key', 'in', list(set(lines.mapped('tp_serial_key')))),
            ('state', '!=', 'rejected'),
            ('not_received', '=', False),
            ('rma_id.state', 'in', OPEN_RMA_STATES),
        ])
        for line in lines:
            clash = others.filtered(lambda other: other.tp_serial_key == line.tp_serial_key and other.id != line.id)[:1]
            if not clash:
                continue
            if clash.rma_id == line.rma_id:
                raise ValidationError(self.env._(
                    "Serial %(serial)s is entered twice on %(rma)s.", serial=line.tp_serial, rma=line.rma_id.name))
            raise ValidationError(self.env._(
                "Serial %(serial)s is already on open RMA %(rma)s.", serial=line.tp_serial, rma=clash.rma_id.name))

    def _sync_inspection_lines(self):
        """Add the active checklist items a device does not have yet, pre-filled with their default option."""
        items = self.env['safex.inspection.item'].search([])
        commands_by_line = {}
        for line in self:
            missing = items - line.inspection_line_ids.item_id
            if missing:
                commands_by_line[line] = [
                    fields.Command.create({'item_id': item.id, 'option_id': item.default_option_id.id})
                    for item in missing
                ]
        for line, commands in commands_by_line.items():
            line.sudo().inspection_line_ids = commands

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------

    def _safex_reload_action(self):
        """Reload the screen after a device step: the device dialog opened from the RMA closes and the
        RMA (state, Dispatch button, banners) is read again, so no manual refresh is needed."""
        return {'type': 'ir.actions.client', 'tag': 'soft_reload'}

    def action_validate_physical_inspection(self):
        for line in self:
            if line.state != 'draft':
                continue
            if line.rma_id.state != 'received':
                raise UserError(self.env._(
                    "%s: the parcel must be received before the physical inspection.", line.display_name))
            if line.not_received:
                raise UserError(self.env._(
                    "%s is marked as Not Received: it cannot be inspected.", line.display_name))
            line._sync_inspection_lines()
            missing = line.inspection_line_ids.filtered(
                lambda result: result.item_id.active and result.item_id.required and not result.option_id
            ).item_id.mapped('name')
            if missing:
                raise UserError(self.env._(
                    "%(device)s: complete the inspection checklist (%(fields)s).",
                    device=line.display_name, fields=", ".join(missing)))
            if line.physical_damage_suspected and not line.inspection_photo_ids:
                raise UserError(self.env._(
                    "%s: attach at least one photo documenting the physical damage.", line.display_name))
            vals = {
                'state': 'inspected',
                'physical_inspector_id': line.physical_inspector_id.id or self.env.user.id,
                'physical_inspection_date': fields.Datetime.now(),
            }
            if line.is_third_party:
                vals['warranty_classification'] = THIRD_PARTY_CLASSIFICATION
            elif not line.warranty_classification:
                suggested = line.inspection_line_ids.option_id.filtered('suggested_classification')[:1]
                if suggested:
                    vals['warranty_classification'] = suggested.suggested_classification
            line.write(vals)
        return self._safex_reload_action()

    def action_validate_technical_inspection(self):
        """Route each device: free repair, quotation (chargeable) or return as-is (NFF)."""
        for line in self:
            if line.state != 'inspected':
                raise UserError(self.env._("%s: physical inspection must be validated first.", line.display_name))
            if line.rma_id.state not in ('inspection', 'processing'):
                raise UserError(self.env._("%s: complete the RMA physical inspection first.", line.display_name))
            required = ['technician_id', 'warranty_classification', 'dealer_facing_report']
            if line.warranty_classification != 'no_fault_found':
                required.append('fault_category_ids')
            missing = [line._fields[f].string for f in required if not line[f]]
            if missing:
                raise UserError(self.env._(
                    "%(device)s: fill in %(fields)s.", device=line.display_name, fields=", ".join(missing)))
            # Chargeable and warranty / manufacturing-defect devices are all quoted (the latter at 0.00,
            # CR-08) and wait for the dealer's approval and PO; no fault found goes straight to QC.
            if line.warranty_classification == 'no_fault_found':
                next_state = 'qc_testing'
            else:
                next_state = 'quoted'
            line.write({'state': next_state, 'diagnostic_date': fields.Datetime.now()})
            if line.lot_id:
                line.lot_id.sudo().warranty_classification = line.warranty_classification
            line.rma_id.message_post(body=self.env._(
                "Technical inspection of %(device)s: %(classification)s -> %(state)s",
                device=line.display_name,
                classification=dict(WARRANTY_CLASSIFICATION)[line.warranty_classification],
                state=dict(LINE_STATES)[next_state],
            ))
        self.rma_id._update_processing_state()
        return self._safex_reload_action()

    def _set_po_pending(self):
        """Called once the dealer approved the quotation: work waits for the PO, which SafeX
        verifies against the PO document before repair starts (CR-09)."""
        lines = self.filtered(lambda line: line.state == 'quoted')
        lines.state = 'po_pending'
        for rma in lines.rma_id:
            if rma.po_number and rma.po_status == 'verified':
                # The PO covering the whole RMA was already verified: release the new devices too.
                rma.action_submit_po(rma.po_number)
                continue
            if rma.po_number and rma.po_status == 'none':
                # PO number known before the approval: it still has to be verified.
                rma.write({'po_status': 'submitted', 'po_date': rma.po_date or fields.Datetime.now()})
                rma._schedule_po_verification()
            if not rma.po_pending_since:
                rma.po_pending_since = fields.Datetime.now()
        return lines

    def action_reject(self, reason):
        reason = (reason or '').strip()
        if not reason:
            raise UserError(self.env._("A reason is mandatory to reject a device."))
        for line in self:
            if line.state not in ('inspected', 'quoted', 'po_pending'):
                raise UserError(self.env._("%s can no longer be rejected.", line.display_name))
            line.write({
                'state': 'rejected',
                'rejection_reason': reason,
                'final_test_result': 'pending',
                'quality_check': 'pending',
            })
            line.rma_id.message_post(body=self.env._(
                "%(device)s rejected / return as-is. Reason: %(reason)s", device=line.display_name, reason=reason))
        return True

    def action_complete_repair(self):
        for line in self:
            if line.state != 'in_repair':
                raise UserError(self.env._("%s is not in repair.", line.display_name))
            if not line.repair_work_done:
                raise UserError(self.env._("%s: describe the repair work done.", line.display_name))
            line.write({
                'state': 'qc_testing',
                'repair_date': line.repair_date or fields.Date.context_today(line),
            })
        self._consume_spare_parts()
        return self._safex_reload_action()

    def action_qc_validate(self):
        """Final test + quality check both passed -> device ready for dispatch."""
        for line in self:
            if line.state != 'qc_testing':
                raise UserError(self.env._("%s is not awaiting quality check.", line.display_name))
            if line.final_test_result == 'failed' or line.quality_check == 'failed':
                line.write({'state': 'in_repair', 'final_test_result': 'pending', 'quality_check': 'pending'})
                line.rma_id.message_post(body=self.env._("%s failed QC and was sent back to repair.", line.display_name))
                continue
            if line.final_test_result != 'passed' or line.quality_check != 'passed':
                raise UserError(self.env._(
                    "%s: record a passed Final Test Result and Quality Check.", line.display_name))
            line.write({
                'state': 'ready',
                'quality_check_user_id': line.quality_check_user_id.id or self.env.user.id,
                'quality_check_date': fields.Datetime.now(),
            })
            line._update_serial_history()
        return self._safex_reload_action()

    def _update_serial_history(self):
        for line in self.filtered('lot_id'):
            # All the serial records of the device (linked SafeX companies) keep its service history.
            line.lot_id._safex_device_lots().write({
                'last_repair_date': line.repair_date or fields.Date.context_today(line),
                'last_rma_number': line.rma_id.name,
            })

    def _consume_spare_parts(self):
        self.part_line_ids._consume()

from odoo import fields, models


class SafexDeviceBrand(models.Model):
    """Brand of a third-party (non-SafeX) device sent for repair, e.g. "Zebra". A list maintained by
    SafeX (RMA > Configuration > Third-Party Brands) so the same brand is not typed in different ways."""
    _name = 'safex.device.brand'
    _description = "Third-Party Device Brand"
    _order = 'sequence, name, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ('name_unique', 'UNIQUE(name)', "A brand with this name already exists."),
    ]

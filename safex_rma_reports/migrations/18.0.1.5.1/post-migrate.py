# Third-party devices (Option 1): the RMA emails print the device model / serial from device_model /
# device_serial (set for SafeX and third-party devices alike). The mail templates are noupdate: their
# stored body (every language) is updated here.
REPLACEMENTS = [
    ("line.product_id.display_name or ''", "line.device_model or ''"),
    ("line.product_id.name or ''", "line.device_model or ''"),
    ("line.lot_id.name or ''", "line.device_serial or ''"),
]


def migrate(cr, version):
    cr.execute("""
        SELECT res_id FROM ir_model_data
         WHERE module = 'safex_rma_reports' AND model = 'mail.template'
    """)
    template_ids = tuple(row[0] for row in cr.fetchall())
    if not template_ids:
        return
    for old, new in REPLACEMENTS:
        cr.execute("""
            UPDATE mail_template
               SET body_html = replace(body_html::text, %s, %s)::jsonb
             WHERE id IN %s AND body_html::text LIKE %s
        """, (old, new, template_ids, f'%{old}%'))

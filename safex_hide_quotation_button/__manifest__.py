{
    'name': 'Hide Email Access Button',
    'version': '18.0.2.0.0',
    'category': 'Productivity/Discuss',
    'summary': 'Setting to remove the "View ..." access button from all emails',
    'description': """
Hide Email Access Button
========================
Adds one checkbox in Settings -> General Settings -> Emails ("Hide Email Access Button"). When
enabled, the "View ..." access button (View Quotation / Accept & Sign, View Invoice, View Purchase
Order, View RMA, View Task, ...) is removed from every email, for every company and every
recipient. The heading (document number) and the company footer stay as they are, and the portal
itself stays available: customers, vendors and dealers with a login can still open their documents
from the portal.
    """,
    'author': 'SafeX Instruments',
    'license': 'OEEL-1',
    'depends': [
        'mail',
    ],
    'data': [
        'views/res_config_settings_views.xml',
        'views/mail_notification_layout_templates.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}

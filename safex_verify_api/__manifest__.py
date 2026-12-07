{
    'name': 'SafeX Public Device Verification',
    'version': '18.0.2.0.0',
    'category': 'Inventory/Inventory',
    'summary': 'CR-02: public "Verify your device" page (Serial + IMEI) for the SafeX website, with call history',
    'description': """
SafeX Public Device Verification (CR-02)
========================================
- Public page /safex/verify (no login) for the website's "Verify your device" button: the visitor
  enters the Serial Number and IMEI and sees whether it is a genuine SafeX device sold through a
  channel distributor (product + distributor only). Own template, style and script: the dealer
  portal is not affected.
- Per visitor attempt limit stored in the database (all workers), CSRF protection, optional reCAPTCHA v3.
- Call history for audit (the IMEI is never stored), cleaned up automatically after 90 days.
- Switched on in Inventory > Settings > SafeX Public Device Verification.
- 18.0.2.0.0: the API key endpoint /api/safex/v1/verify and the API keys were removed.
    """,
    'author': 'SafeX Instruments',
    'license': 'OEEL-1',
    'depends': [
        'repair',
        'safex_warranty_core',
    ],
    'data': [
        'security/ir.model.access.csv',
        'views/safex_verify_api_views.xml',
        'views/res_config_settings_views.xml',
        'views/public_verify_templates.xml',
    ],
    'assets': {
        # Own bundle for the public page only (not web.assets_frontend: the portal is not affected)
        'safex_verify_api.assets_public_verify': [
            'safex_verify_api/static/src/scss/public_verify.scss',
            'safex_verify_api/static/src/js/public_verify.js',
        ],
    },
    'installable': True,
    'application': False,
}

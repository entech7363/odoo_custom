{
    'name': 'Entech Navy Text & Invoice Signature',
    'version': '18.0.1.0.0',
    'category': 'Customizations',
    'summary': 'Text colour of printed documents per company, signature and seal on customer invoices',
    'description': """
Entech Navy Text & Invoice Signature
====================================
- Printed documents: text colour per company (e.g. navy blue #002060 on Entech), set in
  Settings > Companies > Configure Document Layout (Text Colour; Clear = normal colours).
- Customer invoices: signature, company seal and signatory name above "Authorized Signature"
  (Configure Document Layout: Invoice Signatory, Invoice Signature, Company Seal).
    """,
    'author': 'Entech',
    'license': 'LGPL-3',
    'depends': [
        'web',
        'account',
        # Its invoice layout holds the "Authorized Signature" block the signature is printed in.
        'amount_in_words_invoice',
    ],
    'data': [
        'reports/report_document_style.xml',
        'views/base_document_layout_views.xml',
    ],
    'installable': True,
    'application': False,
}

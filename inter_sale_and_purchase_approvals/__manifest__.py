{
    'name': "Intergulf Sale and Purchase Approvals",
    'version': '1.13',
    'author': 'AGM Global Services',
    'depends': ['base', 'sale_management', 'sale', 'purchase'],
    'data': [
        'security/ir.model.access.csv',
        'security/groups.xml',
        'data/mail_activity_type_data.xml',
        'data/mail_template_data.xml',
        'views/approvals.xml',
        'views/res_company.xml',
        # 'views/sale_order.xml',
        'views/purchase_order.xml',


    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}

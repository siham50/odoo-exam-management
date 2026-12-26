{
    'name': 'Gestion des examens',
    'version': '20.0.1.0.0',
    'summary': 'Gestion des examens',
    'description': """Application de gestion des examens.""",
    'category': 'Education',
    'depends': ['base', 'website'],
    'data': [
        'security/exam_security.xml',
        'security/ir.access.csv',
        'views/exam_room_views.xml',
        'wizard/exam_room_availability_views.xml',
        'views/exam_menus.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}

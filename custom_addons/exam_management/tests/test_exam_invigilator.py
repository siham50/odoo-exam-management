from psycopg2.errors import CheckViolation, UniqueViolation

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase


class TestExamInvigilator(TransactionCase):
    def setUp(self):
        super().setUp()
        self.invigilators = self.env['exam.invigilator']
        self.values = {
            'name': 'Dupont', 'first_name': 'Amina', 'registration_number': 'I001',
            'invigilator_type': 'permanent_teacher', 'max_per_day': 2, 'max_per_period': 5,
        }

    def test_constraints(self):
        invigilator = self.invigilators.create(self.values)
        with self.assertRaises(UniqueViolation), self.cr.savepoint():
            self.invigilators.create(dict(self.values, name='Autre'))
        for field in ('max_per_day', 'max_per_period'):
            with self.assertRaises(CheckViolation), self.cr.savepoint():
                invigilator.write({field: 0})
        with self.assertRaises(CheckViolation), self.cr.savepoint():
            self.env['exam.invigilator.unavailability'].create({
                'invigilator_id': invigilator.id, 'reason': 'Absence',
                'date_start': '2030-01-01 10:00:00', 'date_end': '2030-01-01 10:00:00',
            })

    def test_availability(self):
        busy = self.invigilators.create(self.values)
        free = self.invigilators.create(dict(self.values, registration_number='I002'))
        inactive = self.invigilators.create(dict(self.values, registration_number='I003', active=False))
        self.env['exam.invigilator.unavailability'].create({
            'invigilator_id': busy.id, 'reason': 'Absence',
            'date_start': '2030-01-01 10:00:00', 'date_end': '2030-01-01 11:00:00',
        })
        wizard = self.env['exam.invigilator.availability'].create({
            'date_start': '2030-01-01 10:30:00', 'date_end': '2030-01-01 12:00:00',
        })
        result = self.invigilators.search(wizard.action_find_invigilators()['domain'])
        self.assertNotIn(busy, result)
        self.assertNotIn(inactive, result)
        self.assertIn(free, result)
        wizard.date_start = '2030-01-01 11:00:00'
        self.assertIn(busy, self.invigilators.search(wizard.action_find_invigilators()['domain']))
        with self.assertRaises(CheckViolation), self.cr.savepoint():
            wizard.date_end = wizard.date_start

    def test_consultation_access(self):
        user = self.env['res.users'].create({
            'name': 'Consultation examens', 'login': 'exam_consultation_test',
            'group_ids': [(6, 0, [self.env.ref('exam_management.group_exam_user').id])],
        })
        invigilator = self.invigilators.create(self.values)
        self.assertEqual(invigilator.with_user(user).name, self.values['name'])
        with self.assertRaises(AccessError), self.cr.savepoint():
            invigilator.with_user(user).write({'name': 'Modification interdite'})

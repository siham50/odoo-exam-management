from psycopg2.errors import CheckViolation, UniqueViolation

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase


class TestExamAcademic(TransactionCase):
    def setUp(self):
        super().setUp()
        self.session = self.env['exam.session'].create({
            'name': 'Session 2030', 'academic_year': '2029-2030', 'session_type': 'normal',
            'semester': 'S1', 'date_start': '2030-01-10', 'date_end': '2030-01-20',
        })
        self.subject = self.env['exam.subject'].create({
            'name': 'Mathématiques', 'code': 'MAT', 'program': 'Sciences', 'level': 'L1', 'semester': 'S1',
        })
        self.group = self.env['exam.group'].create({
            'name': 'Groupe A', 'code': 'GA', 'program': 'Sciences', 'level': 'L1', 'student_count': 20,
        })
        self.responsible = self.env['exam.invigilator'].create({
            'name': 'Alami', 'first_name': 'Salma', 'registration_number': 'I100',
            'invigilator_type': 'permanent_teacher', 'max_per_day': 2, 'max_per_period': 5,
        })
        self.slot = self.env['exam.timeslot'].create({
            'session_id': self.session.id, 'date': '2030-01-10', 'hour_start': 9, 'hour_end': 11,
        })
        self.exam_values = {
            'name': 'Algèbre', 'subject_id': self.subject.id, 'session_id': self.session.id,
            'group_ids': [(6, 0, self.group.ids)], 'program': 'Sciences', 'level': 'L1',
            'semester': 'S1', 'duration_minutes': 90, 'responsible_id': self.responsible.id,
            'exam_type': 'normal', 'timeslot_id': self.slot.id,
        }

    def test_total_updates(self):
        exam = self.env['exam.exam'].create(self.exam_values)
        group2 = self.env['exam.group'].create({
            'name': 'Groupe B', 'code': 'GB', 'program': 'Sciences', 'level': 'L1', 'student_count': 15,
        })
        exam.group_ids = [(4, group2.id)]
        self.assertEqual(exam.student_count, 35)
        self.group.student_count = 22
        self.assertEqual(exam.student_count, 37)
        exam.group_ids = [(3, group2.id)]
        self.assertEqual(exam.student_count, 22)

    def test_dates_hours_and_duration(self):
        exam = self.env['exam.exam'].create(self.exam_values)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.session.date_start = '2030-01-11'
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.slot.date = '2030-01-21'
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.slot.hour_end = 9
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.slot.hour_end = 10
        with self.assertRaises(ValidationError), self.cr.savepoint():
            exam.duration_minutes = 121
        with self.assertRaises(CheckViolation), self.cr.savepoint():
            exam.duration_minutes = 0
        with self.assertRaises(CheckViolation), self.cr.savepoint():
            self.group.student_count = -1

    def test_session_mismatch(self):
        other = self.session.copy({'name': 'Autre session'})
        exam = self.env['exam.exam'].create(self.exam_values)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            exam.session_id = other
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.slot.session_id = other

    def test_unique_codes_and_access(self):
        with self.assertRaises(UniqueViolation), self.cr.savepoint():
            self.subject.copy({'name': 'Autre matière'})
        with self.assertRaises(UniqueViolation), self.cr.savepoint():
            self.group.copy({'name': 'Autre groupe'})
        user = self.env['res.users'].create({
            'name': 'Lecteur des examens', 'login': 'exam_academic_reader_test',
            'group_ids': [(6, 0, [self.env.ref('exam_management.group_exam_user').id])],
        })
        exam = self.env['exam.exam'].create(self.exam_values)
        self.assertEqual(exam.with_user(user).name, 'Algèbre')
        with self.assertRaises(AccessError), self.cr.savepoint():
            exam.with_user(user).write({'name': 'Interdit'})

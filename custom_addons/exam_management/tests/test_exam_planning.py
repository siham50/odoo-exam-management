from datetime import datetime

from psycopg2.errors import CheckViolation, UniqueViolation

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase


class TestExamPlanning(TransactionCase):
    def setUp(self):
        super().setUp()
        session = self.env['exam.session'].create({
            'name': 'Session', 'academic_year': '2029-2030', 'session_type': 'normal',
            'semester': 'S1', 'date_start': '2030-01-01', 'date_end': '2030-01-31',
            'planning_timezone': 'Africa/Casablanca',
        })
        subject = self.env['exam.subject'].create({
            'name': 'Matière', 'code': 'MAT-PLAN', 'program': 'F', 'level': 'L1', 'semester': 'S1',
        })
        group = self.env['exam.group'].create({
            'name': 'Groupe', 'code': 'GR-PLAN', 'program': 'F', 'level': 'L1', 'student_count': 30,
        })
        self.invigilator = self.env['exam.invigilator'].create({
            'name': 'Alami', 'first_name': 'Salma', 'registration_number': 'PLAN001',
            'invigilator_type': 'permanent_teacher', 'max_per_day': 2, 'max_per_period': 5,
        })
        self.room = self.env['exam.room'].create({'name': 'Salle A', 'code': 'PLAN-A', 'capacity': 40})
        self.slot = self.env['exam.timeslot'].create({
            'session_id': session.id, 'date': '2030-01-10', 'hour_start': 9, 'hour_end': 11,
        })
        self.exam = self.env['exam.exam'].create({
            'name': 'Épreuve', 'subject_id': subject.id, 'session_id': session.id,
            'group_ids': [(6, 0, group.ids)], 'program': 'F', 'level': 'L1', 'semester': 'S1',
            'duration_minutes': 90, 'responsible_id': self.invigilator.id, 'exam_type': 'normal',
            'timeslot_id': self.slot.id,
        })

    def test_manual_assignments_and_state(self):
        self.assertEqual(self.exam.planning_state, 'unplanned')
        assignment = self.env['exam.room.assignment'].create({
            'exam_id': self.exam.id, 'room_id': self.room.id, 'student_count': 30,
            'invigilator_ids': [(6, 0, self.invigilator.ids)],
        })
        self.assertEqual(self.exam.planning_state, 'planned')
        self.assertEqual(self.exam.total_room_capacity, 40)
        self.assertEqual(self.exam.allocated_student_count, 30)
        self.assertIn(assignment, self.room.exam_assignment_ids)
        self.assertIn(assignment, self.invigilator.surveillance_assignment_ids)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.room.capacity = 25
        assignment.invigilator_ids = [(5, 0, 0)]
        self.assertEqual(self.exam.planning_state, 'unplanned')
        with self.assertRaises(UniqueViolation), self.cr.savepoint():
            self.env['exam.room.assignment'].create({
                'exam_id': self.exam.id, 'room_id': self.room.id, 'student_count': 1,
            })
        with self.assertRaises(CheckViolation), self.cr.savepoint():
            assignment.student_count = -1

    def test_calendar_timezone_and_slot_changes(self):
        expected = self.slot._local_bounds_utc()
        self.assertEqual((self.exam.planning_start, self.exam.planning_end), expected)
        self.slot.date = '2030-01-11'
        self.assertEqual(self.exam.planning_start, self.slot._local_bounds_utc()[0])
        self.assertEqual(self.exam.planning_start.date(), datetime(2030, 1, 11).date())
        self.slot.session_id.planning_timezone = 'UTC'
        self.assertEqual(self.exam.planning_start, datetime(2030, 1, 11, 9))
        self.exam.timeslot_id = False
        self.assertFalse(self.exam.planning_start)
        self.assertFalse(self.exam.planning_end)

    def test_multiple_rooms_and_allocation_changes(self):
        second_room = self.env['exam.room'].create({
            'name': 'Salle B', 'code': 'PLAN-B', 'capacity': 20,
        })
        second_invigilator = self.invigilator.copy({'registration_number': 'PLAN002'})
        lines = self.env['exam.room.assignment'].create([
            {'exam_id': self.exam.id, 'room_id': self.room.id, 'student_count': 20,
             'invigilator_ids': [(6, 0, self.invigilator.ids)]},
            {'exam_id': self.exam.id, 'room_id': second_room.id, 'student_count': 10,
             'invigilator_ids': [(6, 0, second_invigilator.ids)]},
        ])
        self.assertEqual(self.exam.total_room_capacity, 60)
        self.assertEqual(self.exam.allocated_student_count, 30)
        self.assertEqual(self.exam.planning_state, 'planned')
        lines[1].student_count = 9
        self.assertEqual(self.exam.planning_state, 'unplanned')
        lines[1].unlink()
        self.assertEqual(self.exam.total_room_capacity, 40)

    def test_read_only_access(self):
        assignment = self.env['exam.room.assignment'].create({
            'exam_id': self.exam.id, 'room_id': self.room.id, 'student_count': 20,
        })
        user = self.env['res.users'].create({
            'name': 'Lecteur planification', 'login': 'planning_reader_test',
            'group_ids': [(6, 0, [self.env.ref('exam_management.group_exam_user').id])],
        })
        self.assertEqual(assignment.with_user(user).student_count, 20)
        with self.assertRaises(AccessError), self.cr.savepoint():
            assignment.with_user(user).write({'student_count': 25})

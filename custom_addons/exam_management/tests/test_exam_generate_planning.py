from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase


class TestExamGeneratePlanning(TransactionCase):
    def setUp(self):
        super().setUp()
        self.session = self.env['exam.session'].create({
            'name': 'Session génération', 'academic_year': '2029-2030', 'session_type': 'normal',
            'semester': 'S1', 'date_start': '2030-01-01', 'date_end': '2030-01-31',
            'planning_timezone': 'UTC',
        })
        self.subject = self.env['exam.subject'].create({
            'name': 'Matière', 'code': 'GEN-MAT', 'program': 'F', 'level': 'L1', 'semester': 'S1',
        })
        self.group = self.env['exam.group'].create({
            'name': 'Groupe', 'code': 'GEN-GRP', 'program': 'F', 'level': 'L1', 'student_count': 30,
        })
        self.inv = self.env['exam.invigilator'].create({
            'name': 'Alami', 'first_name': 'Salma', 'registration_number': 'GEN-I1',
            'invigilator_type': 'permanent_teacher', 'max_per_day': 4, 'max_per_period': 5,
        })
        self.inv2 = self.inv.copy({'registration_number': 'GEN-I2'})
        self.slot = self.env['exam.timeslot'].create({
            'session_id': self.session.id, 'date': '2030-01-10', 'hour_start': 9, 'hour_end': 11,
        })
        self.room1 = self.env['exam.room'].create({'name': 'A', 'code': 'GEN-A', 'capacity': 20})
        self.room2 = self.env['exam.room'].create({'name': 'B', 'code': 'GEN-B', 'capacity': 20})
        self.exam = self.env['exam.exam'].create({
            'name': 'Examen', 'subject_id': self.subject.id, 'session_id': self.session.id,
            'group_ids': [(6, 0, self.group.ids)], 'program': 'F', 'level': 'L1', 'semester': 'S1',
            'duration_minutes': 90, 'responsible_id': self.inv.id, 'exam_type': 'normal',
        })
        self.manager = self.env['res.users'].create({
            'name': 'Responsable génération', 'login': 'exam_generation_manager',
            'group_ids': [(6, 0, [self.env.ref('exam_management.group_exam_manager').id])],
        })

    def _wizard(self, **values):
        wizard = self.env['exam.generate.planning'].with_user(self.manager).create(
            dict({'session_id': self.session.id}, **values)
        )
        wizard.action_generate()
        return wizard

    def test_proposal_is_separate_and_apply_splits_rooms(self):
        wizard = self._wizard()
        self.assertEqual(wizard.proposed_count, 1)
        self.assertFalse(self.exam.timeslot_id)
        self.assertFalse(self.exam.room_assignment_ids)
        self.assertEqual(sum(wizard.line_ids.room_ids.mapped('student_count')), 30)
        self.assertEqual(len(wizard.line_ids.room_ids), 2)
        wizard.action_apply()
        self.assertEqual(self.exam.timeslot_id, self.slot)
        self.assertEqual(len(self.exam.room_assignment_ids), 2)
        self.assertEqual(self.exam.planning_state, 'planned')

    def test_preserve_and_confirm_replanning(self):
        self.exam.timeslot_id = self.slot
        wizard = self._wizard()
        self.assertEqual(wizard.preserved_count, 1)
        wizard.action_apply()
        self.assertEqual(self.exam.timeslot_id, self.slot)
        replacement = self._wizard(replace_all=True)
        self.assertEqual(self.exam.timeslot_id, self.slot)
        with self.assertRaises(UserError), self.cr.savepoint():
            replacement.action_apply()
        replacement.confirm_replace = True
        replacement.action_apply()
        self.assertEqual(self.exam.planning_state, 'planned')

    def test_unavailable_type_and_stale_proposal(self):
        self.exam.required_room_type = 'computer_lab'
        failed = self._wizard()
        self.assertEqual(failed.failed_count, 1)
        self.assertTrue(failed.line_ids.reason)
        self.assertFalse(self.exam.timeslot_id)
        self.exam.required_room_type = False
        proposed = self._wizard()
        self.exam.timeslot_id = self.slot
        with self.assertRaises(UserError), self.cr.savepoint():
            proposed.action_apply()

    def test_edited_proposal_revalidated(self):
        wizard = self._wizard()
        wizard.line_ids.room_ids[0].student_count = 100
        with self.assertRaises(ValidationError), self.cr.savepoint():
            wizard.action_apply()
        self.assertFalse(self.exam.timeslot_id)

    def test_balances_load_and_is_deterministic(self):
        self.room1.capacity = 40
        self.slot.copy({'hour_start': 11, 'hour_end': 13})
        self.exam.copy({'name': 'Examen 2'})
        first = self._wizard()
        second = self._wizard()
        def result(wizard):
            return [(line.exam_id.id, line.timeslot_id.id,
                     [(room.room_id.id, room.invigilator_ids.ids) for room in line.room_ids])
                    for line in wizard.line_ids.sorted(key=lambda item: item.exam_id.id)]
        self.assertEqual(result(first), result(second))
        first.action_apply()
        invigilators = self.session.exam_ids.mapped('room_assignment_ids.invigilator_ids')
        self.assertEqual(set(invigilators.ids), {self.inv.id, self.inv2.id})

    def test_consultation_cannot_generate(self):
        reader = self.env['res.users'].create({
            'name': 'Consultation génération', 'login': 'exam_generation_reader',
            'group_ids': [(6, 0, [self.env.ref('exam_management.group_exam_user').id])],
        })
        with self.assertRaises(AccessError):
            self.session.with_user(reader).action_open_generate_planning()

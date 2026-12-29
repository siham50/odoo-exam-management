from odoo.exceptions import ValidationError

from .test_exam_planning import TestExamPlanning


class TestExamConstraints(TestExamPlanning):
    def _assignment(self, exam=None, room=None, invigilator=None):
        return self.env['exam.room.assignment'].create({
            'exam_id': (exam or self.exam).id,
            'room_id': (room or self.room).id,
            'student_count': 30,
            'invigilator_ids': [(6, 0, (invigilator or self.invigilator).ids)],
        })

    def _other_exam(self, start, end, group=None):
        slot = self.slot.copy({'hour_start': start, 'hour_end': end})
        group = group or self.exam.group_ids.copy({'name': 'Autre', 'code': 'OTHER-PLAN'})
        return self.exam.copy({'name': 'Autre examen', 'timeslot_id': slot.id,
                               'group_ids': [(6, 0, group.ids)]})

    def test_room_conflict_and_group_conflict(self):
        self._assignment()
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._other_exam(10, 12, self.exam.group_ids)
        other = self._other_exam(10, 12)
        other_inv = self.invigilator.copy({'registration_number': 'PLAN003'})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._assignment(other, invigilator=other_inv)

    def test_unavailability_and_room_status(self):
        self._assignment()
        start, end = self.slot._local_bounds_utc()
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.env['exam.room.unavailability'].create({
                'room_id': self.room.id, 'date_start': start, 'date_end': end, 'reason': 'Travaux',
            })
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.env['exam.invigilator.unavailability'].create({
                'invigilator_id': self.invigilator.id, 'date_start': start, 'date_end': end, 'reason': 'Absence',
            })
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.room.state = 'unavailable'
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.invigilator.active = False

    def test_consecutive_slots_limits_and_rest(self):
        self._assignment()
        other = self._other_exam(11, 13)
        self._assignment(other)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.invigilator.max_per_day = 1
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.invigilator.max_per_period = 1
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.exam.session_id.min_rest_minutes = 30
        with self.assertRaises(ValidationError), self.cr.savepoint():
            other.timeslot_id.hour_start = 10.5

    def test_surveillance_conflict_and_configuration(self):
        self._assignment()
        other = self._other_exam(10, 12)
        second_room = self.room.copy({'name': 'Salle B', 'code': 'PLAN-C'})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._assignment(other, room=second_room)
        self.exam.session_id.min_invigilators = 2
        self.assertEqual(self.exam.planning_state, 'unplanned')
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.exam.action_check_planning()
        second_inv = self.invigilator.copy({'registration_number': 'PLAN004'})
        self.exam.room_assignment_ids.invigilator_ids = [(4, second_inv.id)]
        self.assertTrue(self.exam.action_check_planning())
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.exam.session_id.max_invigilators = 1

    def test_exact_minimum_rest_is_allowed(self):
        self.exam.session_id.min_rest_minutes = 30
        self._assignment()
        other = self._other_exam(11.5, 13.5)
        self._assignment(other)
        self.assertEqual(other.planning_state, 'planned')

    def test_availability_considers_assignments(self):
        self._assignment()
        start, end = self.slot._local_bounds_utc()
        room_wizard = self.env['exam.room.availability'].create({'date_start': start, 'date_end': end})
        inv_wizard = self.env['exam.invigilator.availability'].create({'date_start': start, 'date_end': end})
        self.assertNotIn(self.room, self.env['exam.room'].search(room_wizard.action_find_rooms()['domain']))
        self.assertNotIn(self.invigilator, self.env['exam.invigilator'].search(inv_wizard.action_find_invigilators()['domain']))
        room_wizard.write({'date_start': end, 'date_end': end.replace(hour=end.hour + 1)})
        self.assertIn(self.room, self.env['exam.room'].search(room_wizard.action_find_rooms()['domain']))

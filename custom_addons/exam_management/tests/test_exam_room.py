from psycopg2.errors import CheckViolation, UniqueViolation
from odoo.tests import TransactionCase


class TestExamRoom(TransactionCase):
    def test_room_constraints(self):
        room = self.env['exam.room'].create({'name': 'A', 'code': 'A', 'capacity': 20})
        with self.assertRaises(UniqueViolation), self.cr.savepoint():
            self.env['exam.room'].create({'name': 'B', 'code': room.code, 'capacity': 10})
        with self.assertRaises(CheckViolation), self.cr.savepoint():
            room.capacity = 0

    def test_availability_and_dates(self):
        rooms = self.env['exam.room']
        busy = rooms.create({'name': 'Occupée', 'code': 'O', 'capacity': 20})
        free = rooms.create({'name': 'Libre', 'code': 'L', 'capacity': 20})
        disabled = rooms.create({'name': 'Fermée', 'code': 'F', 'capacity': 20, 'state': 'unavailable'})
        values = {'room_id': busy.id, 'date_start': '2030-01-01 10:00:00',
                  'date_end': '2030-01-01 11:00:00', 'reason': 'Entretien'}
        self.env['exam.room.unavailability'].create(values)
        with self.assertRaises(CheckViolation), self.cr.savepoint():
            self.env['exam.room.unavailability'].create(dict(values, date_end=values['date_start']))
        wizard = self.env['exam.room.availability'].create({
            'date_start': '2030-01-01 10:30:00', 'date_end': '2030-01-01 12:00:00',
        })
        result = rooms.search(wizard.action_find_rooms()['domain'])
        self.assertNotIn(busy, result)
        self.assertNotIn(disabled, result)
        self.assertIn(free, result)
        wizard.write({'date_start': '2030-01-01 11:00:00'})
        self.assertIn(busy, rooms.search(wizard.action_find_rooms()['domain']))
        with self.assertRaises(CheckViolation), self.cr.savepoint():
            wizard.write({'date_end': wizard.date_start})

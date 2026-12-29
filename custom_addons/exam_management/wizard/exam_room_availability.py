from odoo import fields, models


class ExamRoomAvailability(models.TransientModel):
    _name = 'exam.room.availability'
    _description = 'Recherche des salles disponibles'

    date_start = fields.Datetime(string='Début', required=True)
    date_end = fields.Datetime(string='Fin', required=True)

    _dates_order = models.Constraint(
        'CHECK(date_end > date_start)', 'La fin doit être postérieure au début.',
    )

    def action_find_rooms(self):
        self.ensure_one()
        unavailable = self.env['exam.room.unavailability'].search([
            ('date_start', '<', self.date_end),
            ('date_end', '>', self.date_start),
        ])
        occupied = self.env['exam.room.assignment'].sudo().search([
            ('exam_id.planning_start', '<', self.date_end),
            ('exam_id.planning_end', '>', self.date_start),
        ])
        return {
            'type': 'ir.actions.act_window',
            'name': 'Salles disponibles',
            'res_model': 'exam.room',
            'view_mode': 'list,form',
            'domain': [('state', '=', 'available'), ('id', 'not in', (unavailable.room_id | occupied.room_id).ids)],
            'target': 'current',
        }

from odoo import fields, models


class ExamInvigilatorAvailability(models.TransientModel):
    _name = 'exam.invigilator.availability'
    _description = 'Recherche des intervenants disponibles'

    date_start = fields.Datetime(string='Début', required=True)
    date_end = fields.Datetime(string='Fin', required=True)

    _dates_order = models.Constraint(
        'CHECK(date_end > date_start)', 'La fin doit être postérieure au début.',
    )

    def action_find_invigilators(self):
        self.ensure_one()
        unavailable = self.env['exam.invigilator.unavailability'].search([
            ('date_start', '<', self.date_end),
            ('date_end', '>', self.date_start),
        ])
        return {
            'type': 'ir.actions.act_window',
            'name': 'Intervenants disponibles',
            'res_model': 'exam.invigilator',
            'view_mode': 'list,form',
            'domain': [('active', '=', True), ('id', 'not in', unavailable.invigilator_id.ids)],
            'target': 'current',
        }

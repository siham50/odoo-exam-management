from odoo import fields, models


class ExamRoom(models.Model):
    _name = 'exam.room'
    _description = "Salle d'examen"
    _order = 'name, id'

    name = fields.Char(string='Nom', required=True)
    code = fields.Char(string='Code', required=True)
    capacity = fields.Integer(string='Capacité', required=True)
    room_type = fields.Selection(
        [('classroom', 'Salle classique'), ('amphitheater', 'Amphithéâtre'),
         ('computer_lab', 'Laboratoire informatique')],
        string='Type', required=True, default='classroom',
    )
    state = fields.Selection(
        [('available', 'Disponible'), ('unavailable', 'Indisponible')],
        string='État', required=True, default='available',
    )
    unavailability_ids = fields.One2many(
        'exam.room.unavailability', 'room_id', string='Indisponibilités',
    )

    _code_unique = models.Constraint('UNIQUE(code)', 'Le code de la salle doit être unique.')
    _capacity_positive = models.Constraint(
        'CHECK(capacity > 0)', 'La capacité doit être strictement positive.',
    )


class ExamRoomUnavailability(models.Model):
    _name = 'exam.room.unavailability'
    _description = "Indisponibilité d'une salle d'examen"
    _order = 'date_start desc, id desc'
    _rec_name = 'room_id'

    room_id = fields.Many2one(
        'exam.room', string='Salle', required=True, ondelete='cascade', index=True,
    )
    date_start = fields.Datetime(string='Début', required=True, index=True)
    date_end = fields.Datetime(string='Fin', required=True, index=True)
    reason = fields.Char(string='Motif', required=True)

    _dates_order = models.Constraint(
        'CHECK(date_end > date_start)', 'La fin doit être postérieure au début.',
    )

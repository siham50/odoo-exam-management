from odoo import api, fields, models


class ExamInvigilator(models.Model):
    _name = 'exam.invigilator'
    _description = 'Intervenant de surveillance'
    _order = 'name, first_name, id'

    name = fields.Char(string='Nom', required=True)
    first_name = fields.Char(string='Prénom', required=True)
    registration_number = fields.Char(string='Matricule', required=True)
    email = fields.Char(string='Email professionnel')
    department = fields.Char(string='Département / Service')
    invigilator_type = fields.Selection(
        [('permanent_teacher', 'Enseignant permanent'),
         ('part_time_teacher', 'Vacataire'),
         ('administrative_staff', 'Personnel administratif')],
        string="Type d'intervenant", required=True,
    )
    max_per_day = fields.Integer(string='Maximum de surveillances par jour', required=True, default=1)
    max_per_period = fields.Integer(string='Maximum de surveillances par session', required=True, default=1)
    active = fields.Boolean(string='Actif', default=True)
    unavailability_ids = fields.One2many(
        'exam.invigilator.unavailability', 'invigilator_id', string='Indisponibilités',
    )

    _registration_number_unique = models.Constraint(
        'UNIQUE(registration_number)', 'Le matricule doit être unique.',
    )
    _max_per_day_positive = models.Constraint(
        'CHECK(max_per_day > 0)', 'Le maximum par jour doit être strictement positif.',
    )
    _max_per_period_positive = models.Constraint(
        'CHECK(max_per_period > 0)', 'Le maximum par période doit être strictement positif.',
    )

    @api.depends('name', 'first_name', 'registration_number')
    def _compute_display_name(self):
        for invigilator in self:
            invigilator.display_name = ' '.join(filter(None, [
                invigilator.name, invigilator.first_name,
                f'({invigilator.registration_number})' if invigilator.registration_number else False,
            ]))


class ExamInvigilatorUnavailability(models.Model):
    _name = 'exam.invigilator.unavailability'
    _description = "Indisponibilité d'un intervenant"
    _order = 'date_start desc, id desc'
    _rec_name = 'invigilator_id'

    invigilator_id = fields.Many2one(
        'exam.invigilator', string='Intervenant', required=True, ondelete='cascade', index=True,
    )
    date_start = fields.Datetime(string='Début', required=True, index=True)
    date_end = fields.Datetime(string='Fin', required=True, index=True)
    reason = fields.Char(string='Motif', required=True)

    _dates_order = models.Constraint(
        'CHECK(date_end > date_start)', 'La fin doit être postérieure au début.',
    )

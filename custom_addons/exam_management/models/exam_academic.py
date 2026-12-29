from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ExamSubject(models.Model):
    _name = 'exam.subject'
    _description = "Matière d'examen"
    _order = 'name, id'

    name = fields.Char(string='Intitulé', required=True)
    code = fields.Char(string='Code', required=True)
    program = fields.Char(string='Filière', required=True)
    level = fields.Char(string='Niveau', required=True)
    semester = fields.Char(string='Semestre', required=True)

    _code_unique = models.Constraint('UNIQUE(code)', 'Le code de la matière doit être unique.')


class ExamGroup(models.Model):
    _name = 'exam.group'
    _description = "Groupe d'étudiants"
    _order = 'name, id'

    name = fields.Char(string='Nom', required=True)
    code = fields.Char(string='Code', required=True)
    program = fields.Char(string='Filière', required=True)
    level = fields.Char(string='Niveau', required=True)
    student_count = fields.Integer(string='Effectif', required=True)

    _code_unique = models.Constraint('UNIQUE(code)', 'Le code du groupe doit être unique.')
    _student_count_nonnegative = models.Constraint(
        'CHECK(student_count >= 0)', "L'effectif ne peut pas être négatif.",
    )


class ExamSession(models.Model):
    _name = 'exam.session'
    _description = "Session d'examens"
    _order = 'date_start desc, id desc'

    name = fields.Char(string='Nom', required=True)
    academic_year = fields.Char(string='Année universitaire', required=True)
    session_type = fields.Selection(
        [('normal', 'Normale'), ('resit', 'Rattrapage'), ('other', 'Autre')],
        string='Type de session', required=True,
    )
    semester = fields.Char(string='Semestre', required=True)
    date_start = fields.Date(string='Date de début', required=True)
    date_end = fields.Date(string='Date de fin', required=True)
    state = fields.Selection(
        [('draft', 'Brouillon'), ('validated', 'Validé'), ('published', 'Publié')],
        string='État', required=True, default='draft', copy=False,
    )
    timeslot_ids = fields.One2many('exam.timeslot', 'session_id', string='Créneaux')
    exam_ids = fields.One2many('exam.exam', 'session_id', string='Examens')

    _dates_order = models.Constraint(
        'CHECK(date_end >= date_start)', 'La fin de session ne peut pas précéder son début.',
    )

    @api.constrains('date_start', 'date_end')
    def _check_timeslot_dates(self):
        for session in self:
            if session.date_start and session.date_end and any(
                slot.date < session.date_start or slot.date > session.date_end
                for slot in session.timeslot_ids if slot.date
            ):
                raise ValidationError('Les créneaux doivent rester dans les dates de leur session.')


class ExamTimeslot(models.Model):
    _name = 'exam.timeslot'
    _description = "Créneau d'examen"
    _order = 'date, hour_start, id'
    _rec_name = 'date'

    session_id = fields.Many2one('exam.session', string='Session', required=True, ondelete='restrict', index=True)
    date = fields.Date(string='Date', required=True, index=True)
    hour_start = fields.Float(string='Heure de début', required=True)
    hour_end = fields.Float(string='Heure de fin', required=True)
    exam_ids = fields.One2many('exam.exam', 'timeslot_id', string='Examens')

    _hours_valid = models.Constraint(
        'CHECK(hour_start >= 0 AND hour_start < 24 AND hour_end > hour_start AND hour_end <= 24)',
        "Les heures doivent être comprises entre 00:00 et 24:00 et la fin doit suivre le début.",
    )

    @api.depends('session_id', 'date', 'hour_start', 'hour_end')
    def _compute_display_name(self):
        for slot in self:
            def format_hour(value):
                minutes = round(value * 60)
                return f'{minutes // 60:02d}:{minutes % 60:02d}'
            slot.display_name = f'{slot.session_id.name or ""} - {slot.date or ""} {format_hour(slot.hour_start)}–{format_hour(slot.hour_end)}'

    @api.constrains('session_id', 'date', 'hour_start', 'hour_end')
    def _check_session_and_exams(self):
        for slot in self:
            if slot.date and slot.session_id and not slot.session_id.date_start <= slot.date <= slot.session_id.date_end:
                raise ValidationError('La date du créneau doit appartenir à sa session.')
            for exam in slot.exam_ids:
                if exam.session_id != slot.session_id:
                    raise ValidationError("Le créneau et l'examen doivent appartenir à la même session.")
                if exam.duration_minutes > (slot.hour_end - slot.hour_start) * 60 + 0.000001:
                    raise ValidationError("La durée de l'examen ne peut pas dépasser celle du créneau.")


class ExamExam(models.Model):
    _name = 'exam.exam'
    _description = 'Examen'
    _order = 'name, id'

    name = fields.Char(string='Intitulé', required=True)
    subject_id = fields.Many2one('exam.subject', string='Matière', required=True, ondelete='restrict')
    session_id = fields.Many2one('exam.session', string='Session', required=True, ondelete='restrict', index=True)
    group_ids = fields.Many2many('exam.group', string='Groupes concernés', required=True)
    program = fields.Char(string='Filière', required=True)
    level = fields.Char(string='Niveau', required=True)
    semester = fields.Char(string='Semestre', required=True)
    duration_minutes = fields.Integer(string='Durée (minutes)', required=True)
    student_count = fields.Integer(string='Effectif total', compute='_compute_student_count', store=True)
    responsible_id = fields.Many2one('exam.invigilator', string="Responsable de l'épreuve", required=True, ondelete='restrict')
    exam_type = fields.Selection(
        [('normal', 'Normal'), ('resit', 'Rattrapage'), ('test', 'Contrôle')],
        string="Type d'examen", required=True,
    )
    timeslot_id = fields.Many2one('exam.timeslot', string='Créneau', ondelete='restrict', domain="[('session_id', '=', session_id)]")
    required_room_type = fields.Selection(
        [('classroom', 'Salle classique'), ('amphitheater', 'Amphithéâtre'),
         ('computer_lab', 'Laboratoire informatique')],
        string='Type de salle requis', help='Laisser vide pour accepter tous les types de salle.',
    )

    _duration_positive = models.Constraint(
        'CHECK(duration_minutes > 0)', 'La durée doit être strictement positive.',
    )

    @api.depends('group_ids', 'group_ids.student_count')
    def _compute_student_count(self):
        for exam in self:
            exam.student_count = sum(exam.group_ids.mapped('student_count'))

    @api.constrains('session_id', 'timeslot_id', 'duration_minutes')
    def _check_timeslot(self):
        for exam in self:
            if exam.timeslot_id and exam.timeslot_id.session_id != exam.session_id:
                raise ValidationError("Le créneau et l'examen doivent appartenir à la même session.")
            if exam.timeslot_id and exam.duration_minutes > (exam.timeslot_id.hour_end - exam.timeslot_id.hour_start) * 60 + 0.000001:
                raise ValidationError("La durée de l'examen ne peut pas dépasser celle du créneau.")

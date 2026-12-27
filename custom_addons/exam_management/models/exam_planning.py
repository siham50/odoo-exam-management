from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ExamSession(models.Model):
    _inherit = 'exam.session'

    planning_timezone = fields.Selection(
        selection=lambda self: [(tz, tz) for tz in pytz.common_timezones],
        string='Fuseau horaire des créneaux', required=True,
        default=lambda self: self.env.user.tz if self.env.user.tz in pytz.common_timezones else 'UTC',
        help='Les dates et heures des créneaux sont interprétées dans ce fuseau.',
    )

    @api.constrains('planning_timezone')
    def _check_planning_timezone(self):
        for session in self:
            session.timeslot_ids._check_local_times()


class ExamTimeslot(models.Model):
    _inherit = 'exam.timeslot'

    def _local_bounds_utc(self):
        self.ensure_one()
        if not self.date or not self.session_id.planning_timezone:
            return False, False
        zone = pytz.timezone(self.session_id.planning_timezone)
        base = datetime.combine(self.date, time.min)
        try:
            start = zone.localize(base + timedelta(hours=self.hour_start), is_dst=None)
            end = zone.localize(base + timedelta(hours=self.hour_end), is_dst=None)
        except (pytz.AmbiguousTimeError, pytz.NonExistentTimeError):
            raise ValidationError("Les heures du créneau sont ambiguës ou inexistantes dans le fuseau de la session.")
        if end <= start:
            raise ValidationError("La fin du créneau doit être postérieure à son début dans le fuseau de la session.")
        return (start.astimezone(pytz.UTC).replace(tzinfo=None),
                end.astimezone(pytz.UTC).replace(tzinfo=None))

    @api.constrains('date', 'hour_start', 'hour_end', 'session_id')
    def _check_local_times(self):
        for slot in self:
            slot._local_bounds_utc()


class ExamExam(models.Model):
    _inherit = 'exam.exam'

    room_assignment_ids = fields.One2many('exam.room.assignment', 'exam_id', string='Affectations des salles')
    total_room_capacity = fields.Integer(string='Capacité totale mobilisée', compute='_compute_planning', store=True)
    allocated_student_count = fields.Integer(string='Effectif affecté', compute='_compute_planning', store=True)
    planning_state = fields.Selection(
        [('unplanned', 'Non planifié'), ('planned', 'Planifié')],
        string='Planification', compute='_compute_planning', store=True,
    )
    planning_start = fields.Datetime(string='Début', compute='_compute_planning_dates', store=True)
    planning_end = fields.Datetime(string='Fin', compute='_compute_planning_dates', store=True)

    @api.depends('timeslot_id', 'student_count', 'room_assignment_ids',
                 'session_id.min_invigilators', 'session_id.max_invigilators',
                 'room_assignment_ids.student_count', 'room_assignment_ids.room_id.capacity',
                 'room_assignment_ids.invigilator_ids', 'room_assignment_ids.invigilator_ids.active')
    def _compute_planning(self):
        for exam in self:
            assignments = exam.room_assignment_ids
            exam.total_room_capacity = sum(assignments.mapped('room_id.capacity'))
            exam.allocated_student_count = sum(assignments.mapped('student_count'))
            complete = (exam.timeslot_id and assignments and exam.student_count > 0
                        and exam.allocated_student_count == exam.student_count
                        and all(line.student_count > 0 and line.student_count <= line.room_id.capacity
                                and len(line.invigilator_ids) >= exam.session_id.min_invigilators
                                and (not exam.session_id.max_invigilators
                                     or len(line.invigilator_ids) <= exam.session_id.max_invigilators)
                                for line in assignments))
            exam.planning_state = 'planned' if complete else 'unplanned'

    @api.depends('timeslot_id.date', 'timeslot_id.hour_start', 'timeslot_id.hour_end',
                 'timeslot_id.session_id.planning_timezone')
    def _compute_planning_dates(self):
        for exam in self:
            exam.planning_start, exam.planning_end = (
                exam.timeslot_id._local_bounds_utc() if exam.timeslot_id else (False, False)
            )


class ExamRoomAssignment(models.Model):
    _name = 'exam.room.assignment'
    _description = "Affectation d'une salle à un examen"
    _order = 'exam_id, room_id, id'
    _rec_name = 'room_id'

    exam_id = fields.Many2one('exam.exam', string='Examen', required=True, ondelete='cascade', index=True)
    room_id = fields.Many2one('exam.room', string='Salle', required=True, ondelete='restrict', index=True)
    student_count = fields.Integer(string='Effectif affecté', required=True, default=0)
    room_capacity = fields.Integer(string='Capacité de la salle', related='room_id.capacity')
    invigilator_ids = fields.Many2many(
        'exam.invigilator', 'exam_assignment_invigilator_rel', 'assignment_id', 'invigilator_id',
        string='Surveillants',
    )
    timeslot_id = fields.Many2one(related='exam_id.timeslot_id', string='Créneau')
    session_id = fields.Many2one(related='exam_id.session_id', string='Session')

    _exam_room_unique = models.Constraint(
        'UNIQUE(exam_id, room_id)', 'Une salle ne peut être ajoutée qu’une fois au même examen.',
    )
    _student_count_nonnegative = models.Constraint(
        'CHECK(student_count >= 0)', "L'effectif affecté ne peut pas être négatif.",
    )


class ExamRoom(models.Model):
    _inherit = 'exam.room'

    exam_assignment_ids = fields.One2many('exam.room.assignment', 'room_id', string='Examens affectés')


class ExamInvigilator(models.Model):
    _inherit = 'exam.invigilator'

    surveillance_assignment_ids = fields.Many2many(
        'exam.room.assignment', 'exam_assignment_invigilator_rel', 'invigilator_id', 'assignment_id',
        string='Surveillances affectées',
    )

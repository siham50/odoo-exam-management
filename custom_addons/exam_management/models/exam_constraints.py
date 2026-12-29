from datetime import timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ExamPlanningLock(models.Model):
    _name = 'exam.planning.lock'
    _description = 'Verrou des contraintes de planification'

    name = fields.Char(required=True)
    counter = fields.Integer(default=0)

    @api.model
    def _serialize(self):
        lock = self.env.ref('exam_management.planning_constraint_lock')
        # A row update also forces a serialization failure for stale repeatable-read
        # snapshots, rather than checking conflicts against an obsolete snapshot.
        self.env.cr.execute('UPDATE exam_planning_lock SET counter = counter + 1 WHERE id = %s', [lock.id])


class ExamSessionConstraints(models.Model):
    _inherit = 'exam.session'

    min_invigilators = fields.Integer(string='Surveillants minimum par salle', required=True, default=1)
    max_invigilators = fields.Integer(string='Surveillants maximum par salle', default=0,
                                      help='Zéro signifie sans maximum.')
    min_rest_minutes = fields.Integer(string='Repos minimal (minutes)', required=True, default=0)

    _invigilator_limits = models.Constraint(
        'CHECK(min_invigilators >= 1 AND max_invigilators >= 0 AND '
        '(max_invigilators = 0 OR max_invigilators >= min_invigilators) AND min_rest_minutes >= 0)',
        'Le minimum doit être positif, le maximum nul ou supérieur au minimum, et le repos positif ou nul.',
    )

    def write(self, vals):
        relevant = {'planning_timezone', 'min_invigilators', 'max_invigilators', 'min_rest_minutes'} & vals.keys()
        if relevant:
            self.env['exam.planning.lock']._serialize()
        result = super().write(vals)
        if relevant:
            self.mapped('exam_ids')._check_business_constraints()
        return result


class ExamConstraints(models.Model):
    _inherit = 'exam.exam'

    def _check_business_constraints(self, require_complete=False):
        """Validate candidate exams; callable by manual and future automatic planning."""
        Exam = self.env['exam.exam'].sudo().with_context(active_test=False)
        Assignment = self.env['exam.room.assignment'].sudo().with_context(active_test=False)
        all_exams = Exam.search([('timeslot_id', '!=', False)])
        all_assignments = Assignment.search([('exam_id.timeslot_id', '!=', False)])
        targets = self.sudo().with_context(active_test=False).exists()
        requested = targets
        affected_invigilators = targets.mapped('room_assignment_ids.invigilator_ids')
        if affected_invigilators:
            targets |= all_assignments.filtered(
                lambda item: bool(item.invigilator_ids & affected_invigilators)
            ).mapped('exam_id')
        for exam in targets:
            slot = exam.timeslot_id
            bounds = slot._local_bounds_utc() if slot else (False, False)
            start, end = bounds
            if slot and exam.duration_minutes > (end - start).total_seconds() / 60 + 0.000001:
                raise ValidationError("La durée de l'examen « %s » dépasse la durée réelle de son créneau." % exam.name)
            if require_complete and exam in requested and (not slot or not exam.room_assignment_ids):
                raise ValidationError("L'examen « %s » doit avoir un créneau et au moins une salle." % exam.name)
            if start:
                for other in all_exams - exam:
                    other_start, other_end = other.timeslot_id._local_bounds_utc()
                    if start < other_end and end > other_start and exam.group_ids & other.group_ids:
                        raise ValidationError("L'examen « %s » chevauche « %s » pour un même groupe." % (exam.name, other.name))
            if require_complete and exam in requested and sum(exam.room_assignment_ids.mapped('student_count')) != exam.student_count:
                raise ValidationError("L'effectif réparti pour « %s » doit être égal à l'effectif total." % exam.name)
            for line in exam.room_assignment_ids:
                room = line.room_id
                invigilators = line.with_context(active_test=False).invigilator_ids
                if exam.required_room_type and room.room_type != exam.required_room_type:
                    raise ValidationError("La salle « %s » ne correspond pas au type requis pour « %s »." % (room.name, exam.name))
                if line.student_count > room.capacity:
                    raise ValidationError("L'effectif affecté à « %s » dépasse sa capacité (%s)." % (room.name, room.capacity))
                if room.state != 'available':
                    raise ValidationError("La salle « %s » est indisponible." % room.name)
                if any(not inv.active for inv in invigilators):
                    raise ValidationError("Un surveillant affecté à « %s » est inactif." % room.name)
                maximum = exam.session_id.max_invigilators
                if maximum and len(invigilators) > maximum:
                    raise ValidationError("La salle « %s » dépasse le maximum de %s surveillants." % (room.name, maximum))
                if require_complete and exam in requested and (line.student_count <= 0 or len(invigilators) < exam.session_id.min_invigilators):
                    raise ValidationError("La salle « %s » doit avoir un effectif positif et au moins %s surveillant(s)." % (room.name, exam.session_id.min_invigilators))
                if not start:
                    continue
                unavailable_rooms = self.env['exam.room.unavailability'].sudo().search_count([
                    ('room_id', '=', room.id), ('date_start', '<', end), ('date_end', '>', start),
                ])
                if unavailable_rooms:
                    raise ValidationError("La salle « %s » est indisponible pendant l'examen « %s »." % (room.name, exam.name))
                for other in all_assignments - line:
                    other_start, other_end = other.exam_id.timeslot_id._local_bounds_utc()
                    overlap = start < other_end and end > other_start
                    if overlap and other.room_id == room:
                        raise ValidationError("La salle « %s » est déjà affectée à l'examen « %s » sur ce créneau." % (room.name, other.exam_id.name))
                    common = invigilators & other.with_context(active_test=False).invigilator_ids
                    if common:
                        rest = max(exam.session_id.min_rest_minutes, other.exam_id.session_id.min_rest_minutes)
                        if start < other_end + timedelta(minutes=rest) and end + timedelta(minutes=rest) > other_start:
                            raise ValidationError("Le surveillant « %s » est déjà affecté ou son repos minimal de %s minutes n'est pas respecté." % (common[0].display_name, rest))
                for inv in invigilators:
                    if self.env['exam.invigilator.unavailability'].sudo().search_count([
                        ('invigilator_id', '=', inv.id), ('date_start', '<', end), ('date_end', '>', start),
                    ]):
                        raise ValidationError("Le surveillant « %s » est indisponible pendant cet examen." % inv.display_name)
                    zone = pytz.timezone(exam.session_id.planning_timezone)
                    local_day = pytz.UTC.localize(start).astimezone(zone).date()
                    personal = all_assignments.filtered(lambda item: inv in item.with_context(active_test=False).invigilator_ids)
                    daily = sum(pytz.UTC.localize(item.exam_id.timeslot_id._local_bounds_utc()[0]).astimezone(zone).date() == local_day for item in personal)
                    period = len(personal.filtered(lambda item: item.exam_id.session_id == exam.session_id))
                    if daily > inv.max_per_day:
                        raise ValidationError("Le maximum quotidien de surveillances de « %s » est dépassé." % inv.display_name)
                    if period > inv.max_per_period:
                        raise ValidationError("Le maximum de surveillances de « %s » pour cette session est dépassé." % inv.display_name)
        return True

    def action_check_planning(self):
        self._check_business_constraints(require_complete=True)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        self.env['exam.planning.lock']._serialize()
        records = super().create(vals_list)
        records._check_business_constraints()
        return records

    def write(self, vals):
        relevant = {'timeslot_id', 'session_id', 'group_ids', 'duration_minutes', 'required_room_type'} & vals.keys()
        if relevant or {'name', 'subject_id', 'exam_type', 'program', 'level', 'semester', 'responsible_id'} & vals.keys():
            self.env['exam.planning.lock']._serialize()
        result = super().write(vals)
        if relevant:
            self._check_business_constraints()
        return result

    def unlink(self):
        self.env['exam.planning.lock']._serialize()
        return super().unlink()


class ExamRoomAssignmentConstraints(models.Model):
    _inherit = 'exam.room.assignment'

    @api.model_create_multi
    def create(self, vals_list):
        self.env['exam.planning.lock']._serialize()
        records = super().create(vals_list)
        records.mapped('exam_id')._check_business_constraints()
        return records

    def write(self, vals):
        self.env['exam.planning.lock']._serialize()
        exams = self.mapped('exam_id')
        result = super().write(vals)
        (exams | self.mapped('exam_id'))._check_business_constraints()
        return result

    def unlink(self):
        self.env['exam.planning.lock']._serialize()
        return super().unlink()


class ExamTimeslotConstraints(models.Model):
    _inherit = 'exam.timeslot'

    def write(self, vals):
        relevant = {'date', 'hour_start', 'hour_end', 'session_id'} & vals.keys()
        if relevant:
            self.env['exam.planning.lock']._serialize()
        result = super().write(vals)
        if relevant:
            self.mapped('exam_ids')._check_business_constraints()
        return result


class ExamRoomConstraints(models.Model):
    _inherit = 'exam.room'

    def write(self, vals):
        relevant = {'capacity', 'state', 'room_type'} & vals.keys()
        if relevant or 'name' in vals:
            self.env['exam.planning.lock']._serialize()
        result = super().write(vals)
        if relevant:
            self.sudo().mapped('exam_assignment_ids.exam_id')._check_business_constraints()
        return result


class ExamInvigilatorConstraints(models.Model):
    _inherit = 'exam.invigilator'

    def write(self, vals):
        relevant = {'active', 'max_per_day', 'max_per_period', 'surveillance_assignment_ids'} & vals.keys()
        if relevant or {'name', 'first_name', 'registration_number', 'email', 'user_id'} & vals.keys():
            self.env['exam.planning.lock']._serialize()
        exams = self.sudo().with_context(active_test=False).mapped('surveillance_assignment_ids.exam_id')
        result = super().write(vals)
        if relevant:
            (exams | self.sudo().with_context(active_test=False).mapped('surveillance_assignment_ids.exam_id'))._check_business_constraints()
        return result


class ExamGroupPublicationLock(models.Model):
    _inherit = 'exam.group'

    def write(self, vals):
        if 'student_count' in vals:
            self.env['exam.planning.lock']._serialize()
        return super().write(vals)


class ExamRoomUnavailabilityConstraints(models.Model):
    _inherit = 'exam.room.unavailability'

    @api.model_create_multi
    def create(self, vals_list):
        self.env['exam.planning.lock']._serialize()
        records = super().create(vals_list)
        records.sudo().mapped('room_id.exam_assignment_ids.exam_id')._check_business_constraints()
        return records

    def write(self, vals):
        self.env['exam.planning.lock']._serialize()
        result = super().write(vals)
        self.sudo().mapped('room_id.exam_assignment_ids.exam_id')._check_business_constraints()
        return result


class ExamInvigilatorUnavailabilityConstraints(models.Model):
    _inherit = 'exam.invigilator.unavailability'

    @api.model_create_multi
    def create(self, vals_list):
        self.env['exam.planning.lock']._serialize()
        records = super().create(vals_list)
        records.sudo().with_context(active_test=False).mapped('invigilator_id.surveillance_assignment_ids.exam_id')._check_business_constraints()
        return records

    def write(self, vals):
        self.env['exam.planning.lock']._serialize()
        result = super().write(vals)
        self.sudo().with_context(active_test=False).mapped('invigilator_id.surveillance_assignment_ids.exam_id')._check_business_constraints()
        return result

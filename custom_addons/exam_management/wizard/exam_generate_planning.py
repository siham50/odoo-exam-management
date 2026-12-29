import json
from itertools import combinations, islice

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class _TrialFailed(Exception):
    pass


class _SimulationFinished(Exception):
    pass


class ExamSessionGenerate(models.Model):
    _inherit = 'exam.session'

    def action_open_generate_planning(self):
        self.ensure_one()
        if not self.env.user.has_group('exam_management.group_exam_manager'):
            raise AccessError('Seul un responsable peut générer une proposition.')
        return {
            'type': 'ir.actions.act_window', 'name': 'Générer le planning',
            'res_model': 'exam.generate.planning', 'view_mode': 'form', 'target': 'new',
            'context': {'default_session_id': self.id},
        }


class ExamGeneratePlanning(models.TransientModel):
    _name = 'exam.generate.planning'
    _description = 'Proposition de planification automatique'

    session_id = fields.Many2one('exam.session', string='Session', required=True, readonly=True)
    replace_all = fields.Boolean(string='Replanifier tous les examens', default=False)
    generated_replace_all = fields.Boolean(readonly=True)
    confirm_replace = fields.Boolean(string='Je confirme le remplacement complet des affectations')
    state = fields.Selection([('draft', 'Paramètres'), ('proposal', 'Proposition'), ('applied', 'Appliquée')],
                             default='draft', required=True, readonly=True)
    snapshot = fields.Text(readonly=True)
    line_ids = fields.One2many('exam.generate.line', 'wizard_id', string='Bilan et proposition')
    proposed_count = fields.Integer(string='Proposés', compute='_compute_counts')
    preserved_count = fields.Integer(string='Conservés', compute='_compute_counts')
    failed_count = fields.Integer(string='Non planifiés', compute='_compute_counts')

    @api.depends('line_ids.status')
    def _compute_counts(self):
        for wizard in self:
            wizard.proposed_count = len(wizard.line_ids.filtered(lambda line: line.status == 'proposed'))
            wizard.preserved_count = len(wizard.line_ids.filtered(lambda line: line.status == 'preserved'))
            wizard.failed_count = len(wizard.line_ids.filtered(lambda line: line.status == 'failed'))

    def _check_manager(self):
        if not self.env.user.has_group('exam_management.group_exam_manager'):
            raise AccessError('Seul un responsable peut gérer une proposition de planning.')

    def _snapshot(self):
        self.ensure_one()
        exams = self.env['exam.exam'].search([('session_id', '=', self.session_id.id)], order='id')
        return json.dumps([{
            'exam': exam.id, 'slot': exam.timeslot_id.id or False,
            'assignments': sorted((line.room_id.id, line.student_count,
                                   sorted(line.with_context(active_test=False).invigilator_ids.ids))
                                  for line in exam.room_assignment_ids),
        } for exam in exams], sort_keys=True)

    def _candidate_rooms(self, exam):
        domain = [('state', '=', 'available')]
        if exam.required_room_type:
            domain.append(('room_type', '=', exam.required_room_type))
        return self.env['exam.room'].search(domain, order='capacity desc, id')

    def _sorted_invigilators(self, session):
        assignments = self.env['exam.room.assignment'].search([('exam_id.session_id', '=', session.id),
                                                                ('exam_id.timeslot_id', '!=', False)])
        counts = {}
        for assignment in assignments:
            for invigilator in assignment.invigilator_ids:
                counts[invigilator.id] = counts.get(invigilator.id, 0) + 1
        invigilators = self.env['exam.invigilator'].search([('active', '=', True)])
        return sorted(invigilators, key=lambda inv: (counts.get(inv.id, 0), inv.id))

    @staticmethod
    def _remember_failure(reasons, error):
        message = str(error).strip()
        if message and message not in reasons and len(reasons) < 5:
            reasons.append(message)

    def _assign_rooms(self, exam, room_counts, index, budget, reasons):
        if index == len(room_counts):
            exam._check_business_constraints(require_complete=True)
            return True
        room, count = room_counts[index]
        minimum = exam.session_id.min_invigilators
        candidates = self._sorted_invigilators(exam.session_id)
        if len(candidates) < minimum:
            self._remember_failure(reasons, 'Nombre de surveillants actifs insuffisant.')
            return False
        for invigilators in islice(combinations(candidates, minimum), 40):
            if budget[0] <= 0:
                return False
            budget[0] -= 1
            try:
                with self.env.cr.savepoint():
                    self.env['exam.room.assignment'].create({
                        'exam_id': exam.id, 'room_id': room.id, 'student_count': count,
                        'invigilator_ids': [(6, 0, [inv.id for inv in invigilators])],
                    })
                    if not self._assign_rooms(exam, room_counts, index + 1, budget, reasons):
                        raise _TrialFailed()
                    return True
            except ValidationError as error:
                self._remember_failure(reasons, error)
            except _TrialFailed:
                pass
        return False

    def _solve_exam(self, exam):
        reasons = []
        if exam.student_count <= 0:
            return False, ['Effectif de l’examen nul : aucune répartition possible.']
        slots = exam.session_id.timeslot_ids.sorted(key=lambda slot: (slot.date, slot.hour_start, slot.id))
        if not slots:
            return False, ['Aucun créneau défini pour la session.']
        rooms = self._candidate_rooms(exam)
        if sum(rooms.mapped('capacity')) < exam.student_count:
            return False, ['Capacité totale insuffisante pour le type de salle requis.']
        budget = [400]
        for slot in slots:
            if budget[0] <= 0:
                break
            for number in range(1, min(len(rooms), 8) + 1):
                for selected in islice(combinations(rooms, number), 100):
                    if budget[0] <= 0:
                        break
                    budget[0] -= 1
                    if sum(room.capacity for room in selected) < exam.student_count:
                        continue
                    remaining = exam.student_count
                    room_counts = []
                    for room in selected:
                        count = min(remaining, room.capacity)
                        if count:
                            room_counts.append((room, count))
                            remaining -= count
                    if len(room_counts) != number:
                        continue
                    try:
                        with self.env.cr.savepoint():
                            exam.write({'timeslot_id': slot.id})
                            if not self._assign_rooms(exam, room_counts, 0, budget, reasons):
                                raise _TrialFailed()
                            return True, reasons
                    except ValidationError as error:
                        self._remember_failure(reasons, error)
                    except _TrialFailed:
                        pass
        if budget[0] <= 0:
            reasons.append('Limite de recherche atteinte ; une solution peut exister hors des essais effectués.')
        elif not reasons:
            reasons.append('Aucune combinaison de créneau, salles et surveillants compatible trouvée.')
        reasons.append('Recherche limitée : les combinaisons possibles ne sont pas toutes explorées.')
        return False, reasons

    def action_generate(self):
        self.ensure_one()
        self._check_manager()
        if self.state != 'draft':
            raise UserError('Cette proposition a déjà été générée.')
        self.env['exam.planning.lock']._serialize()
        snapshot = self._snapshot()
        replacement = self.replace_all
        exams = self.env['exam.exam'].search([('session_id', '=', self.session_id.id)], order='student_count desc, duration_minutes desc, id')
        lines = []
        try:
            with self.env.cr.savepoint():
                if replacement:
                    exams.mapped('room_assignment_ids').unlink()
                    exams.write({'timeslot_id': False})
                for exam in exams:
                    if not replacement and (exam.timeslot_id or exam.room_assignment_ids):
                        lines.append({'exam_id': exam.id, 'status': 'preserved',
                                      'reason': 'Affectations existantes conservées.'})
                        continue
                    success, reasons = self._solve_exam(exam)
                    if success:
                        lines.append({
                            'exam_id': exam.id, 'status': 'proposed', 'timeslot_id': exam.timeslot_id.id,
                            'room_ids': [(0, 0, {'room_id': line.room_id.id, 'student_count': line.student_count,
                                                'invigilator_ids': [(6, 0, line.invigilator_ids.ids)]})
                                         for line in exam.room_assignment_ids],
                        })
                    else:
                        lines.append({'exam_id': exam.id, 'status': 'failed', 'reason': '\n'.join(reasons)})
                raise _SimulationFinished()
        except _SimulationFinished:
            pass
        self.write({'snapshot': snapshot, 'generated_replace_all': replacement, 'confirm_replace': False,
                    'state': 'proposal', 'line_ids': [(5, 0, 0)] + [(0, 0, line) for line in lines]})
        return self._reopen()

    def action_apply(self):
        self.ensure_one()
        self._check_manager()
        if self.state != 'proposal':
            raise UserError('Générez une proposition avant de l’appliquer.')
        if self.replace_all != self.generated_replace_all:
            raise UserError('Le mode a changé depuis la génération. Générez une nouvelle proposition.')
        if self.generated_replace_all and not self.confirm_replace:
            raise UserError('Confirmez explicitement le remplacement complet des affectations.')
        self.env['exam.planning.lock']._serialize()
        if self._snapshot() != self.snapshot:
            raise UserError('La session a changé depuis la génération. Générez une nouvelle proposition.')
        exams = self.env['exam.exam'].search([('session_id', '=', self.session_id.id)])
        lines = self.line_ids
        if len(lines) != len(exams) or set(lines.mapped('exam_id').ids) != set(exams.ids):
            raise ValidationError('La proposition doit contenir chaque examen de la session une seule fois.')
        if self.generated_replace_all:
            exams.mapped('room_assignment_ids').unlink()
            exams.write({'timeslot_id': False})
        for line in lines.filtered(lambda item: item.status == 'proposed').sorted(key=lambda item: item.exam_id.id):
            exam = line.exam_id
            if not self.generated_replace_all and (exam.timeslot_id or exam.room_assignment_ids):
                raise ValidationError('Les affectations existantes de « %s » ne peuvent pas être remplacées.' % exam.name)
            if not line.timeslot_id or line.timeslot_id.session_id != self.session_id:
                raise ValidationError('Le créneau proposé pour « %s » doit appartenir à la session.' % exam.name)
            exam.write({'timeslot_id': line.timeslot_id.id})
            for room_line in line.room_ids:
                self.env['exam.room.assignment'].create({
                    'exam_id': exam.id, 'room_id': room_line.room_id.id,
                    'student_count': room_line.student_count,
                    'invigilator_ids': [(6, 0, room_line.invigilator_ids.ids)],
                })
            exam._check_business_constraints(require_complete=True)
        self.state = 'applied'
        return self._reopen()

    def _reopen(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'new'}


class ExamGenerateLine(models.TransientModel):
    _name = 'exam.generate.line'
    _description = 'Résultat de génération pour un examen'

    wizard_id = fields.Many2one('exam.generate.planning', required=True, ondelete='cascade')
    session_id = fields.Many2one(related='wizard_id.session_id')
    exam_id = fields.Many2one('exam.exam', string='Examen', required=True, readonly=True)
    status = fields.Selection([('proposed', 'Proposé'), ('preserved', 'Conservé'), ('failed', 'Non planifié')],
                              string='Résultat', required=True)
    reason = fields.Text(string='Explication', readonly=True)
    timeslot_id = fields.Many2one('exam.timeslot', string='Créneau')
    room_ids = fields.One2many('exam.generate.room', 'line_id', string='Salles proposées')


class ExamGenerateRoom(models.TransientModel):
    _name = 'exam.generate.room'
    _description = 'Salle proposée pour un examen'

    line_id = fields.Many2one('exam.generate.line', required=True, ondelete='cascade')
    room_id = fields.Many2one('exam.room', string='Salle', required=True)
    student_count = fields.Integer(string='Effectif affecté', required=True)
    invigilator_ids = fields.Many2many('exam.invigilator', string='Surveillants')

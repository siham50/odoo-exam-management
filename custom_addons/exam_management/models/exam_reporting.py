from odoo import api, fields, models, tools
from odoo.exceptions import AccessError, UserError


def _rows_for_exam(exam, invigilator=None):
    slot = exam.timeslot_id
    session = exam.session_id
    assignments = exam.room_assignment_ids
    if invigilator:
        assignments = assignments.filtered(lambda line: invigilator in line.with_context(active_test=False).invigilator_ids)
    rows = []
    for line in assignments.sorted(key=lambda item: (item.room_id.name or '', item.id)):
        rows.append({
            'date': slot.date.strftime('%d/%m/%Y') if slot else 'Non planifié',
            'hours': '%s–%s' % (session._hour(slot.hour_start), session._hour(slot.hour_end)) if slot else '—',
            'exam': exam.name, 'subject': exam.subject_id.name,
            'room': line.room_id.name, 'groups': ', '.join(exam.group_ids.mapped('name')),
            'count': line.student_count, 'total': exam.student_count,
            'invigilators': ', '.join(line.with_context(active_test=False).invigilator_ids.mapped('display_name')),
        })
    if not rows and not invigilator:
        rows.append({
            'date': slot.date.strftime('%d/%m/%Y') if slot else 'Non planifié',
            'hours': '%s–%s' % (session._hour(slot.hour_start), session._hour(slot.hour_end)) if slot else '—',
            'exam': exam.name, 'subject': exam.subject_id.name, 'room': 'Non affectée',
            'groups': ', '.join(exam.group_ids.mapped('name')), 'count': 0,
            'total': exam.student_count, 'invigilators': '—',
        })
    return rows


class ExamSessionReportActions(models.Model):
    _inherit = 'exam.session'

    def action_print_session_planning(self):
        if not self.env.user.has_group('exam_management.group_exam_manager'):
            raise AccessError('Le rapport global est réservé aux responsables des examens.')
        self.check_access('read')
        return self.env.ref('exam_management.action_report_session_planning').report_action(self)


class ExamInvigilatorReportActions(models.Model):
    _inherit = 'exam.invigilator'

    can_view_individual = fields.Boolean(compute='_compute_can_view_individual')

    @api.depends_context('uid')
    @api.depends('user_id')
    def _compute_can_view_individual(self):
        manager = self.env.user.has_group('exam_management.group_exam_manager')
        for invigilator in self:
            invigilator.can_view_individual = manager or invigilator.user_id.id == self.env.uid

    def _check_individual_access(self):
        self.check_access('read')
        if not self.env.user.has_group('exam_management.group_exam_manager'):
            if any(invigilator.user_id.id != self.env.uid for invigilator in self):
                raise AccessError('Vous ne pouvez consulter que votre propre planning individuel.')

    def action_print_individual_planning(self):
        self._check_individual_access()
        return self.env.ref('exam_management.action_report_invigilator_planning').report_action(self)

    def action_open_individual_calendar(self):
        self.ensure_one()
        self._check_individual_access()
        action = self.env['ir.actions.actions']._for_xml_id('exam_management.action_exam_individual_calendar')
        action['domain'] = [('invigilator_id', '=', self.id)]
        return action


class ExamPlanningSearch(models.Model):
    _inherit = 'exam.exam'

    search_room_id = fields.Many2one('exam.room', string='Salle', compute='_compute_search_resources', search='_search_room')
    search_invigilator_id = fields.Many2one('exam.invigilator', string='Intervenant', compute='_compute_search_resources', search='_search_invigilator')

    def _compute_search_resources(self):
        for exam in self:
            exam.search_room_id = False
            exam.search_invigilator_id = False

    @api.model
    def _search_room(self, operator, value):
        return [('room_assignment_ids.room_id', operator, value)]

    @api.model
    def _search_invigilator(self, operator, value):
        return [('room_assignment_ids.invigilator_ids', operator, value)]


class ExamIndividualCalendar(models.Model):
    _name = 'exam.individual.calendar'
    _description = 'Surveillance individuelle'
    _auto = False
    _order = 'date_start, id'
    _rec_name = 'exam_id'

    assignment_id = fields.Many2one('exam.room.assignment', string='Affectation', readonly=True)
    invigilator_id = fields.Many2one('exam.invigilator', string='Intervenant', readonly=True)
    exam_id = fields.Many2one('exam.exam', string='Examen', readonly=True)
    session_id = fields.Many2one('exam.session', string='Session', readonly=True)
    room_id = fields.Many2one('exam.room', string='Salle', readonly=True)
    date_start = fields.Datetime(string='Début', readonly=True)
    date_end = fields.Datetime(string='Fin', readonly=True)
    student_count = fields.Integer(string='Effectif affecté', readonly=True)
    exam_label = fields.Char(related='exam_id.name', string='Examen', compute_sudo=True)
    session_label = fields.Char(related='session_id.name', string='Session', compute_sudo=True)
    room_label = fields.Char(related='room_id.name', string='Salle', compute_sudo=True)

    def action_print_my_planning(self):
        if not (self.env.user.has_group('exam_management.group_exam_invigilator')
                or self.env.user.has_group('exam_management.group_exam_user')):
            raise AccessError('Cette action est réservée aux utilisateurs de la gestion des examens.')
        invigilators = self.env['exam.invigilator'].sudo().with_context(active_test=False).search([
            ('user_id', '=', self.env.uid),
        ])
        if not invigilators:
            raise UserError('Aucun intervenant ne correspond à votre utilisateur Odoo.')
        return self.env.ref('exam_management.action_report_invigilator_planning').report_action(invigilators)

    def init(self):
        # The association table may be created later during a fresh installation.
        self.env.registry.post_init(self._create_calendar_view)

    def _create_calendar_view(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute('''
            CREATE VIEW exam_individual_calendar AS
            SELECT (((a.id::bigint + r.invigilator_id::bigint) *
                     (a.id::bigint + r.invigilator_id::bigint + 1)) / 2 + r.invigilator_id::bigint) AS id,
                   a.id AS assignment_id, r.invigilator_id AS invigilator_id,
                   e.id AS exam_id, e.session_id AS session_id, a.room_id AS room_id,
                   e.planning_start AS date_start, e.planning_end AS date_end,
                   a.student_count AS student_count
              FROM exam_room_assignment a
              JOIN exam_assignment_invigilator_rel r ON r.assignment_id = a.id
              JOIN exam_exam e ON e.id = a.exam_id
             WHERE e.planning_start IS NOT NULL AND e.planning_end IS NOT NULL
        ''')


class ExamInvigilatorCalendar(models.Model):
    _name = 'exam.invigilator.calendar'
    _description = 'Mes surveillances en lecture seule'
    _auto = False
    _order = 'date_start, id'
    _rec_name = 'exam_label'
    _depends = {
        'exam.room.assignment': ['exam_id', 'room_id', 'student_count', 'invigilator_ids'],
        'exam.invigilator': ['user_id'],
        'exam.exam': ['name', 'session_id', 'planning_start', 'planning_end'],
        'exam.session': ['name'],
        'exam.room': ['name'],
    }

    owner_user_id = fields.Integer(string='Utilisateur', readonly=True)
    exam_label = fields.Char(string='Examen', readonly=True)
    session_label = fields.Char(string='Session', readonly=True)
    room_label = fields.Char(string='Salle', readonly=True)
    date_start = fields.Datetime(string='Début', readonly=True)
    date_end = fields.Datetime(string='Fin', readonly=True)
    student_count = fields.Integer(string='Effectif affecté', readonly=True)

    def action_print_my_planning(self):
        return self.env['exam.individual.calendar'].action_print_my_planning()

    def init(self):
        self.env.registry.post_init(self._create_invigilator_calendar_view)

    def _create_invigilator_calendar_view(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute('''
            CREATE VIEW exam_invigilator_calendar AS
            SELECT (((a.id::bigint + r.invigilator_id::bigint) *
                     (a.id::bigint + r.invigilator_id::bigint + 1)) / 2 + r.invigilator_id::bigint) AS id,
                   i.user_id AS owner_user_id, e.name AS exam_label,
                   s.name AS session_label, room.name AS room_label,
                   e.planning_start AS date_start, e.planning_end AS date_end,
                   a.student_count AS student_count
              FROM exam_room_assignment a
              JOIN exam_assignment_invigilator_rel r ON r.assignment_id = a.id
              JOIN exam_invigilator i ON i.id = r.invigilator_id
              JOIN exam_exam e ON e.id = a.exam_id
              JOIN exam_session s ON s.id = e.session_id
              JOIN exam_room room ON room.id = a.room_id
             WHERE e.planning_start IS NOT NULL AND e.planning_end IS NOT NULL
        ''')


class ReportExamSessionPlanning(models.AbstractModel):
    _name = 'report.exam_management.report_session_planning'
    _description = 'Rapport du planning global'

    @api.model
    def _get_report_values(self, docids, data=None):
        if not self.env.user.has_group('exam_management.group_exam_manager'):
            raise AccessError('Le rapport global est réservé aux responsables des examens.')
        docs = self.env['exam.session'].browse(docids).exists()
        docs.check_access('read')
        rows = {}
        for session in docs:
            exams = session.exam_ids.sorted(key=lambda exam: (
                exam.timeslot_id.date or fields.Date.to_date('9999-12-31'),
                exam.timeslot_id.hour_start if exam.timeslot_id else 0, exam.id,
            ))
            rows[session.id] = [row for exam in exams for row in _rows_for_exam(exam)]
        return {'doc_ids': docs.ids, 'doc_model': 'exam.session', 'docs': docs, 'rows': rows}


class ReportExamInvigilatorPlanning(models.AbstractModel):
    _name = 'report.exam_management.report_invigilator_planning'
    _description = 'Rapport individuel de surveillance'

    @api.model
    def _get_report_values(self, docids, data=None):
        if (self.env.user.has_group('exam_management.group_exam_invigilator')
                and not self.env.user.has_group('exam_management.group_exam_user')):
            docs = self.env['exam.invigilator'].sudo().with_context(active_test=False).browse(docids).exists()
            if any(doc.user_id.id != self.env.uid for doc in docs):
                raise AccessError('Vous ne pouvez consulter que votre propre planning individuel.')
        else:
            docs = self.env['exam.invigilator'].browse(docids).exists()
            docs._check_individual_access()
        schedules = {}
        for invigilator in docs:
            assignments = invigilator.surveillance_assignment_ids
            sessions = assignments.mapped('exam_id.session_id').sorted(key=lambda session: (session.date_start, session.id))
            grouped = []
            for session in sessions:
                exams = assignments.filtered(lambda item: item.exam_id.session_id == session).mapped('exam_id')
                exams = exams.sorted(key=lambda exam: (exam.timeslot_id.date or fields.Date.to_date('9999-12-31'),
                                                       exam.timeslot_id.hour_start if exam.timeslot_id else 0, exam.id))
                grouped.append({'session': session, 'rows': [row for exam in exams for row in _rows_for_exam(exam, invigilator)]})
            schedules[invigilator.id] = grouped
        return {'doc_ids': docs.ids, 'doc_model': 'exam.invigilator', 'docs': docs, 'schedules': schedules}


class ExamGlobalPlanning(models.Model):
    _name = 'exam.global.planning'
    _description = 'Planning global en lecture seule'
    _auto = False
    _order = 'planning_start, id'

    name = fields.Char(string='Épreuve', readonly=True)
    subject = fields.Char(string='Matière', readonly=True)
    session = fields.Char(string='Session', readonly=True)
    rooms = fields.Char(string='Salles', readonly=True)
    planning_start = fields.Datetime(string='Début', readonly=True)
    planning_end = fields.Datetime(string='Fin', readonly=True)

    def init(self):
        self.env.registry.post_init(self._create_global_view)

    def _create_global_view(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute('''
            CREATE VIEW exam_global_planning AS
            SELECT e.id, e.name, s.name AS subject, session.name AS session,
                   e.planning_start, e.planning_end,
                   (SELECT string_agg(room.name, ', ' ORDER BY room.name)
                      FROM exam_room_assignment assignment
                      JOIN exam_room room ON room.id = assignment.room_id
                     WHERE assignment.exam_id = e.id) AS rooms
              FROM exam_exam e
              JOIN exam_subject s ON s.id = e.subject_id
              JOIN exam_session session ON session.id = e.session_id
        ''')

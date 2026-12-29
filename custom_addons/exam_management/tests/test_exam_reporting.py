from odoo.exceptions import AccessError
from odoo.tests import HttpCase, TransactionCase


class TestExamReporting(TransactionCase):
    def setUp(self):
        super().setUp()
        group_user = self.env.ref('exam_management.group_exam_user')
        group_manager = self.env.ref('exam_management.group_exam_manager')
        Users = self.env['res.users']
        self.user1 = Users.create({'name': 'Surveillant un', 'login': 'report_user_one',
                                   'group_ids': [(6, 0, group_user.ids)]})
        self.user2 = Users.create({'name': 'Surveillant deux', 'login': 'report_user_two',
                                   'group_ids': [(6, 0, group_user.ids)]})
        self.manager = Users.create({'name': 'Responsable rapports', 'login': 'report_manager',
                                    'group_ids': [(6, 0, group_manager.ids)]})
        self.session = self.env['exam.session'].create({
            'name': 'Session rapports', 'academic_year': '2029-2030', 'session_type': 'normal',
            'semester': 'S1', 'date_start': '2030-01-01', 'date_end': '2030-01-31',
            'planning_timezone': 'UTC', 'instructions': 'Présentez-vous en avance.',
        })
        subject = self.env['exam.subject'].create({
            'name': 'Algèbre', 'code': 'REPORT-MAT', 'program': 'F', 'level': 'L1', 'semester': 'S1',
        })
        self.group = self.env['exam.group'].create({
            'name': 'Groupe rapport', 'code': 'REPORT-GRP', 'program': 'F', 'level': 'L1', 'student_count': 30,
        })
        self.inv1 = self.env['exam.invigilator'].create({
            'name': 'Alami', 'first_name': 'Salma', 'registration_number': 'REPORT-I1', 'user_id': self.user1.id,
            'invigilator_type': 'permanent_teacher', 'max_per_day': 2, 'max_per_period': 5,
        })
        self.inv2 = self.inv1.copy({'name': 'Benali', 'registration_number': 'REPORT-I2', 'user_id': self.user2.id})
        self.room1 = self.env['exam.room'].create({'name': 'Salle A', 'code': 'REPORT-A', 'capacity': 20})
        self.room2 = self.env['exam.room'].create({'name': 'Salle B', 'code': 'REPORT-B', 'capacity': 20})
        slot = self.env['exam.timeslot'].create({
            'session_id': self.session.id, 'date': '2030-01-10', 'hour_start': 9, 'hour_end': 11,
        })
        self.exam = self.env['exam.exam'].create({
            'name': 'Épreuve de maths', 'subject_id': subject.id, 'session_id': self.session.id,
            'group_ids': [(6, 0, self.group.ids)], 'program': 'F', 'level': 'L1', 'semester': 'S1',
            'duration_minutes': 90, 'responsible_id': self.inv1.id, 'exam_type': 'normal', 'timeslot_id': slot.id,
        })
        self.env['exam.room.assignment'].create([
            {'exam_id': self.exam.id, 'room_id': self.room1.id, 'student_count': 15,
             'invigilator_ids': [(6, 0, self.inv1.ids)]},
            {'exam_id': self.exam.id, 'room_id': self.room2.id, 'student_count': 15,
             'invigilator_ids': [(6, 0, self.inv2.ids)]},
        ])
        self.env.flush_all()

    def test_global_report_html(self):
        html, kind = self.env['ir.actions.report'].with_user(self.manager)._render_qweb_html(
            'exam_management.report_session_planning', self.session.ids,
        )
        self.assertEqual(kind, 'html')
        content = html.decode()
        for expected in ('Session rapports', 'Algèbre', 'Salle A', 'Salle B', 'Groupe rapport', 'Alami', 'Benali'):
            self.assertIn(expected, content)
        with self.assertRaises(AccessError):
            self.env['ir.actions.report'].with_user(self.user1)._render_qweb_html(
                'exam_management.report_session_planning', self.session.ids,
            )

    def test_individual_report_access_and_content(self):
        reports = self.env['ir.actions.report'].with_user(self.user1)
        html, _kind = reports._render_qweb_html('exam_management.report_invigilator_planning', self.inv1.ids)
        content = html.decode()
        for expected in ('Salle A', 'Algèbre', 'Groupe rapport', 'Présentez-vous en avance.'):
            self.assertIn(expected, content)
        self.assertNotIn('Salle B', content)
        with self.assertRaises(AccessError):
            reports._render_qweb_html('exam_management.report_invigilator_planning', self.inv2.ids)
        with self.assertRaises(AccessError):
            reports._render_qweb_html('exam_management.report_invigilator_planning', (self.inv1 | self.inv2).ids)
        with self.assertRaises(AccessError):
            self.inv2.with_user(self.user1).action_open_individual_calendar()
        self.assertTrue(self.inv2.with_user(self.manager).action_print_individual_planning())

    def test_calendar_access_and_search_filters(self):
        calendar = self.env['exam.individual.calendar']
        own = calendar.with_user(self.user1).search([])
        self.assertEqual(own.mapped('invigilator_id'), self.inv1.with_user(self.user1))
        self.assertEqual(len(calendar.with_user(self.manager).search([('exam_id', '=', self.exam.id)])), 2)
        self.assertFalse(calendar.with_user(self.user1).search([('invigilator_id', '=', self.inv2.id)]))
        other = calendar.sudo().search([('invigilator_id', '=', self.inv2.id)], limit=1)
        with self.assertRaises(AccessError):
            other.with_user(self.user1).read(['exam_id'])
        self.assertIn(self.exam, self.env['exam.exam'].search([('search_room_id', '=', self.room1.id)]))
        self.assertIn(self.exam, self.env['exam.exam'].search([('search_invigilator_id', '=', self.inv1.id)]))
        self.assertIn(self.exam, self.env['exam.exam'].search([('group_ids', 'in', self.group.ids)]))


class TestExamReportingPDF(HttpCase, TestExamReporting):
    def test_render_global_and_individual_pdfs(self):
        reports = self.env['ir.actions.report'].with_user(self.manager).with_context(force_report_rendering=True)
        for report_name, docids in (
            ('exam_management.report_session_planning', self.session.ids),
            ('exam_management.report_invigilator_planning', self.inv1.ids),
        ):
            with self.subTest(report=report_name):
                content, kind = reports._render_qweb_pdf(report_name, docids)
                self.assertEqual(kind, 'pdf')
                self.assertTrue(content.startswith(b'%PDF-'))

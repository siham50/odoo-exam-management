from odoo.exceptions import AccessError
from odoo.tests import HttpCase, TransactionCase
from lxml import html as lxml_html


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
        earlier_slot = self.env['exam.timeslot'].create({
            'session_id': self.session.id, 'date': '2030-01-09', 'hour_start': 9, 'hour_end': 11,
        })
        self.exam.copy({'name': 'Épreuve antérieure', 'timeslot_id': earlier_slot.id})
        self.exam.copy({'name': 'Épreuve sans créneau', 'timeslot_id': False})
        html, kind = self.env['ir.actions.report'].with_user(self.manager)._render_qweb_html(
            'exam_management.report_session_planning', self.session.ids,
        )
        self.assertEqual(kind, 'html')
        content = html.decode()
        for expected in ('Session rapports', 'Algèbre', 'Salle A', 'Salle B', 'Groupe rapport', 'Alami', 'Benali'):
            self.assertIn(expected, content)
        rows = lxml_html.fromstring(content).xpath('//table[contains(@class, "table-bordered")]/tbody/tr')
        self.assertEqual(len(rows), 3)
        self.assertIn('Épreuve antérieure', rows[0].text_content())
        self.assertIn('Non affectée', rows[0].text_content())
        self.assertIn('Épreuve de maths', rows[1].text_content())
        self.assertIn('Épreuve sans créneau', rows[2].text_content())
        cells = rows[1].xpath('./td')
        self.assertEqual([node.text_content().strip() for node in cells[3].xpath('./div')], ['Salle A', 'Salle B'])
        self.assertEqual([' '.join(node.text_content().split()) for node in cells[5].xpath('./div')],
                         ['Salle A : 15', 'Salle B : 15'])
        self.assertIn('Total affecté : 30 / 30', ' '.join(cells[5].text_content().split()))
        invigilators = [' '.join(node.text_content().split()) for node in cells[6].xpath('./div')]
        self.assertIn('Salle A : Alami', invigilators[0])
        self.assertIn('Salle B : Benali', invigilators[1])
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

    def test_invigilator_menu_opens_own_calendar_and_handles_empty_results(self):
        role = self.env.ref('exam_management.group_exam_invigilator')
        users = self.env['res.users'].create([
            {'name': 'Surveillant calendrier', 'login': 'calendar_invigilator', 'group_ids': [(6, 0, role.ids)]},
            {'name': 'Surveillant sans affectation', 'login': 'calendar_empty', 'group_ids': [(6, 0, role.ids)]},
        ])
        self.inv1.user_id = users[0]
        self.env['exam.invigilator'].create({
            'name': 'Sans affectation', 'first_name': 'Samira', 'registration_number': 'REPORT-I3',
            'user_id': users[1].id, 'invigilator_type': 'permanent_teacher',
            'max_per_day': 2, 'max_per_period': 5,
        })
        menu = self.env.ref('exam_management.menu_exam_invigilator_my_calendar')
        action = self.env.ref('exam_management.action_exam_invigilator_my_calendar')
        calendar_view = self.env.ref('exam_management.view_exam_my_surveillance_calendar')
        self.assertEqual(menu.parent_id, self.env.ref('exam_management.menu_exam_management_root'))
        self.assertEqual(menu.action, action)
        self.assertEqual(action.target, 'current')
        self.assertEqual(action.res_model, 'exam.individual.calendar')
        self.assertEqual(tuple(action.views[0]), (calendar_view.id, 'calendar'))
        self.assertEqual([mode for _view_id, mode in action.views], ['calendar', 'list', 'form'])
        self.assertEqual(action.domain, "[('invigilator_id.user_id', '=', uid)]")
        Calendar = self.env['exam.individual.calendar']
        Calendar.with_user(users[0]).get_views([
            (calendar_view.id, 'calendar'), (action.search_view_id.id, 'search'),
        ])
        fields = ['display_name', 'date_start', 'date_end', 'exam_label', 'session_label', 'room_label', 'student_count']
        own = Calendar.with_user(users[0]).search_read([], fields)
        self.assertEqual(len(own), 1)
        self.assertEqual(own[0]['room_label'], 'Salle A')
        self.assertFalse(Calendar.with_user(users[1]).search_read([], fields))
        other = Calendar.sudo().search([('invigilator_id', '=', self.inv2.id)], limit=1)
        with self.assertRaises(AccessError):
            other.with_user(users[0]).read(fields)

    def test_invigilator_role_is_restricted_to_own_schedule(self):
        role = self.env.ref('exam_management.group_exam_invigilator')
        user = self.env['res.users'].create({
            'name': 'Surveillant limité', 'login': 'restricted_invigilator',
            'group_ids': [(6, 0, role.ids)],
        })
        self.inv1.user_id = user
        self.assertFalse(user.has_group('exam_management.group_exam_user'))
        visible = self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()
        for xml_id in ('menu_exam_invigilator_planning', 'menu_exam_invigilator_my_calendar'):
            self.assertIn(self.env.ref('exam_management.' + xml_id).id, visible)
        for xml_id in ('menu_exam_exam', 'menu_exam_session', 'menu_exam_rooms', 'menu_exam_invigilators',
                       'menu_exam_invigilator_list', 'menu_exam_invigilator_unavailability', 'menu_exam_invigilator_availability',
                       'menu_exam_notifications', 'menu_exam_planning', 'menu_exam_my_calendar'):
            self.assertNotIn(self.env.ref('exam_management.' + xml_id).id, visible)
        global_planning = self.env['exam.global.planning'].with_user(user)
        global_planning.get_views([
            (self.env.ref('exam_management.view_exam_global_planning_list').id, 'list'),
            (self.env.ref('exam_management.view_exam_global_planning_calendar').id, 'calendar'),
            (self.env.ref('exam_management.view_exam_global_planning_search').id, 'search'),
        ])
        self.assertIn(self.exam.id, global_planning.search([]).ids)
        self.assertEqual(global_planning.browse(self.exam.id).rooms, 'Salle A, Salle B')
        own = self.env['exam.individual.calendar'].with_user(user).search([])
        self.assertEqual(len(own), 1)
        self.assertEqual(own.room_label, 'Salle A')
        self.assertTrue(own.read(['display_name', 'exam_label', 'session_label', 'room_label']))
        other = self.env['exam.individual.calendar'].sudo().search([('invigilator_id', '=', self.inv2.id)], limit=1)
        with self.assertRaises(AccessError):
            other.with_user(user).read(['room_label'])
        for model in ('exam.exam', 'exam.session', 'exam.room', 'exam.room.assignment'):
            with self.subTest(model=model), self.assertRaises(AccessError):
                self.env[model].with_user(user).search([])
        invigilators = self.env['exam.invigilator'].with_user(user)
        self.assertEqual(invigilators.search([]), self.inv1.with_user(user))
        self.assertEqual(self.inv1.with_user(user).read(['name'])[0]['name'], self.inv1.name)
        with self.assertRaises(AccessError):
            self.inv2.with_user(user).read(['name'])
        for operation in ('create', 'write', 'unlink'):
            with self.subTest(operation=operation), self.assertRaises(AccessError), self.cr.savepoint():
                if operation == 'create':
                    invigilators.create({'name': 'Interdit'})
                elif operation == 'write':
                    self.inv1.with_user(user).write({'name': 'Interdit'})
                else:
                    self.inv1.with_user(user).unlink()
        self.assertIn(self.inv2.id, self.env['exam.invigilator'].with_user(self.manager).search([]).ids)
        self.assertIn(self.inv2.id, self.env['exam.invigilator'].with_user(self.user1).search([]).ids)
        self.inv2.with_user(self.manager).write({'department': 'Service des examens'})
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.inv2.with_user(self.user1).write({'department': 'Interdit'})
        with self.assertRaises(AccessError):
            global_planning.browse(self.exam.id).write({'name': 'Modifié'})
        with self.assertRaises(AccessError):
            own.unlink()
        for method in ('action_validate_planning', 'action_publish_planning', 'action_preview_notifications', 'action_open_generate_planning'):
            with self.subTest(method=method), self.assertRaises(AccessError):
                getattr(self.session.with_user(user), method)()
        self.assertTrue(own.action_print_my_planning())
        reports = self.env['ir.actions.report'].with_user(user)
        html, _kind = reports._render_qweb_html('exam_management.report_invigilator_planning', self.inv1.ids)
        self.assertIn('Salle A', html.decode())
        self.assertNotIn('Salle B', html.decode())
        with self.assertRaises(AccessError):
            reports._render_qweb_html('exam_management.report_invigilator_planning', self.inv2.ids)
        with self.assertRaises(AccessError):
            reports._render_qweb_html('exam_management.report_invigilator_planning', (self.inv1 | self.inv2).ids)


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

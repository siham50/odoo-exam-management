from functools import partial
from unittest.mock import MagicMock, patch

from werkzeug.exceptions import NotFound
from werkzeug.wrappers import Response

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase

from ..controllers import exam_planning
from ..models import exam_publication


class TestExamPublication(TransactionCase):
    def setUp(self):
        super().setUp()
        self.env['ir.config_parameter'].sudo().set_str('web.base.url', 'https://examens.example.org')
        self.manager = self.env['res.users'].create({
            'name': 'Responsable publication', 'login': 'publication_manager_test',
            'group_ids': [(6, 0, [self.env.ref('exam_management.group_exam_manager').id])],
        })
        self.reader = self.env['res.users'].create({
            'name': 'Lecteur publication', 'login': 'publication_reader_test',
            'group_ids': [(6, 0, [self.env.ref('exam_management.group_exam_user').id])],
        })
        self.session = self.env['exam.session'].create({
            'name': 'Session publication', 'academic_year': '2029-2030', 'session_type': 'normal',
            'semester': 'S1', 'date_start': '2030-01-01', 'date_end': '2030-01-31',
            'planning_timezone': 'UTC', 'instructions': 'Présence 30 minutes avant.',
        })
        subject = self.env['exam.subject'].create({
            'name': 'Matière', 'code': 'PUB-MAT', 'program': 'F', 'level': 'L1', 'semester': 'S1',
        })
        group = self.env['exam.group'].create({
            'name': 'Groupe', 'code': 'PUB-GRP', 'program': 'F', 'level': 'L1', 'student_count': 30,
        })
        self.inv1 = self.env['exam.invigilator'].create({
            'name': 'Alami', 'first_name': 'Salma', 'registration_number': 'PUB-I1',
            'email': 'salma@example.org', 'user_id': self.reader.id,
            'invigilator_type': 'permanent_teacher', 'max_per_day': 2, 'max_per_period': 5,
        })
        self.inv2 = self.inv1.copy({'registration_number': 'PUB-I2', 'email': 'autre@example.org', 'user_id': False})
        self.room1 = self.env['exam.room'].create({'name': 'Salle A', 'code': 'PUB-A', 'capacity': 20})
        self.room2 = self.env['exam.room'].create({'name': 'Salle B', 'code': 'PUB-B', 'capacity': 20})
        self.slot = self.env['exam.timeslot'].create({
            'session_id': self.session.id, 'date': '2030-01-10', 'hour_start': 9, 'hour_end': 11,
        })
        self.exam = self.env['exam.exam'].create({
            'name': 'Épreuve', 'subject_id': subject.id, 'session_id': self.session.id,
            'group_ids': [(6, 0, group.ids)], 'program': 'F', 'level': 'L1', 'semester': 'S1',
            'duration_minutes': 90, 'responsible_id': self.inv1.id, 'exam_type': 'normal',
            'timeslot_id': self.slot.id,
        })
        self.lines = self.env['exam.room.assignment'].create([
            {'exam_id': self.exam.id, 'room_id': self.room1.id, 'student_count': 15,
             'invigilator_ids': [(6, 0, self.inv1.ids)]},
            {'exam_id': self.exam.id, 'room_id': self.room2.id, 'student_count': 15,
             'invigilator_ids': [(6, 0, self.inv2.ids)]},
        ])

    def _publish(self):
        session = self.session.with_user(self.manager)
        session.action_validate_planning()
        session.action_publish_planning()

    def test_permissions_and_incomplete_planning(self):
        with self.assertRaises(AccessError):
            self.session.with_user(self.reader).action_validate_planning()
        with self.assertRaises(AccessError):
            self.session.write({'state': 'published'})
        self.lines[0].student_count = 14
        with self.assertRaises(ValidationError):
            self.session.with_user(self.manager).action_validate_planning()

    def test_preview_and_publish_queues_once(self):
        before = self.env['mail.mail'].sudo().search_count([])
        action = self.session.with_user(self.manager).action_preview_notifications()
        previews = self.env['exam.notification.preview'].sudo().search(action['domain'])
        self.assertEqual(len(previews), 2)
        self.assertIn('Présence 30 minutes avant.', previews[0].body_html)
        self.assertEqual(self.env['mail.mail'].sudo().search_count([]), before)
        self._publish()
        history = self.env['exam.notification'].sudo().search([('session_id', '=', self.session.id)])
        self.assertEqual(len(history), 2)
        self.assertEqual(set(history.mapped('status')), {'outgoing'})
        self.assertTrue(history.filtered(lambda item: item.invigilator_id == self.inv1).internal_message_id)
        self.assertIn('2030-01-10', history[0].body_html)
        with self.assertRaises(UserError):
            self.session.with_user(self.manager).action_publish_planning()
        self.session.with_user(self.manager).action_validate_planning()
        self.session.with_user(self.manager).action_publish_planning()
        self.assertEqual(self.env['exam.notification'].sudo().search_count([('session_id', '=', self.session.id)]), 2)

    def test_only_new_mails_are_scheduled_after_publication(self):
        callbacks = self.env.cr.postcommit._funcs
        with patch.object(exam_publication, '_send_publication_emails') as send:
            self.session.with_user(self.manager).action_preview_notifications()
            self.assertFalse([fn for fn in callbacks if isinstance(fn, partial) and fn.func is send])
            self._publish()
            self.assertFalse(send.called)
            pending = [fn for fn in callbacks if isinstance(fn, partial) and fn.func is send]
            self.assertEqual(len(pending), 1)
            mails = self.env['exam.notification'].sudo().search([('session_id', '=', self.session.id)]).mapped('mail_id')
            self.assertEqual(set(pending[0].args[1]), set(mails.ids))
            pending[0]()
            send.assert_called_once_with(self.env.registry, pending[0].args[1])
            callbacks.remove(pending[0])
            self.room1.name = 'Salle modifiée'
            self._publish()
            pending = [fn for fn in callbacks if isinstance(fn, partial) and fn.func is send]
            self.assertEqual(len(pending), 1)
            new = self.env['exam.notification'].sudo().search([
                ('session_id', '=', self.session.id), ('revision', '=', 2),
            ])
            self.assertEqual(len(new), 1)
            self.assertEqual(pending[0].args[1], (new.mail_id.id,))
            callbacks.remove(pending[0])
            self._publish()
            self.assertFalse([fn for fn in callbacks if isinstance(fn, partial) and fn.func is send])

    def test_postcommit_worker_skips_locked_mail_and_isolates_failures(self):
        registry = MagicMock()
        cursor = registry.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [(1,), (2,), None]
        env = MagicMock()
        mail = env.__getitem__.return_value.browse.return_value
        mail.send.side_effect = [RuntimeError('erreur simulée'), None]
        with patch.object(exam_publication.api, 'Environment', return_value=env), \
                self.assertLogs(exam_publication._logger, level='ERROR'):
            exam_publication._send_publication_emails(registry, (1, 2, 3))
        self.assertEqual(registry.cursor.call_count, 3)
        self.assertEqual(mail.send.call_count, 2)
        self.assertTrue(all('FOR UPDATE SKIP LOCKED' in call.args[0] for call in cursor.execute.call_args_list))

    def test_smtp_failure_is_recorded_without_reverting_publication(self):
        self._publish()
        notification = self.env['exam.notification'].sudo().search([
            ('session_id', '=', self.session.id), ('invigilator_id', '=', self.inv1.id),
        ], limit=1)
        with patch.object(type(self.env['ir.mail_server']), '_connect__', side_effect=RuntimeError('SMTP indisponible')):
            notification.mail_id.sudo().send(raise_exception=False)
        self.assertEqual(self.session.state, 'published')
        self.assertEqual(notification.status, 'exception')
        self.assertFalse(notification.sent_at)

    def test_revalidation_only_notifies_affected(self):
        self._publish()
        self.assertFalse(self.session.with_user(self.manager).has_unvalidated_changes)
        self.room1.name = 'Salle modifiée'
        self.assertTrue(self.session.with_user(self.manager).has_unvalidated_changes)
        self.session.with_user(self.manager).action_validate_planning()
        self.assertFalse(self.session.with_user(self.manager).has_unvalidated_changes)
        self.slot.hour_end = 11.5
        with self.assertRaises(UserError):
            self.session.with_user(self.manager).action_publish_planning()
        self.slot.hour_end = 11
        self.session.with_user(self.manager).action_validate_planning()
        self.session.with_user(self.manager).action_publish_planning()
        history = self.env['exam.notification'].sudo().search([('session_id', '=', self.session.id)])
        affected = history.filtered(lambda item: item.invigilator_id == self.inv1).sorted('id')
        self.assertEqual(len(affected), 2)
        self.assertEqual(affected[0].status, 'cancel')
        self.assertEqual(affected[1].status, 'outgoing')
        self.assertEqual(len(history.filtered(lambda item: item.invigilator_id == self.inv2)), 1)

    def test_removed_invigilator_receives_cancellation(self):
        self._publish()
        self.room1.capacity = 40
        self.lines[0].student_count = 30
        self.lines[1].unlink()
        self._publish()
        history = self.env['exam.notification'].sudo().search([('session_id', '=', self.session.id)])
        self.assertEqual(len(history.filtered(lambda item: item.invigilator_id == self.inv1)), 1)
        removed = history.filtered(lambda item: item.invigilator_id == self.inv2).sorted('id')
        self.assertEqual(len(removed), 2)
        self.assertIn('plus de surveillance', removed[-1].body_html)
        class FakeRequest:
            env = self.env

            @staticmethod
            def make_response(body, headers):
                return Response(body, headers=headers)

        with patch.object(exam_planning, 'request', FakeRequest()):
            page = exam_planning.ExamPlanningController().individual_planning(removed[-1].access_token)
            self.assertIn('aucune surveillance affectée', page.get_data(as_text=True))
            self.assertNotIn('Salle A', page.get_data(as_text=True))

    def test_https_required_before_publishing(self):
        self.session.with_user(self.manager).action_validate_planning()
        for url in ('http://examens.example.org', 'http://localhost.example.org',
                    'http://localhost@examens.example.org', 'http://localhost:invalid'):
            with self.subTest(url=url):
                self.env['ir.config_parameter'].sudo().set_str('web.base.url', url)
                with self.assertRaises(UserError), self.cr.savepoint():
                    self.session.with_user(self.manager).action_publish_planning()
        self.assertFalse(self.env['exam.notification'].sudo().search([('session_id', '=', self.session.id)]))

    def _check_local_http_publication(self, url):
        self.env['ir.config_parameter'].sudo().set_str('web.base.url', url)
        self.session.with_user(self.manager).action_validate_planning()
        self.session.with_user(self.manager).action_publish_planning()
        notifications = self.env['exam.notification'].sudo().search([('session_id', '=', self.session.id)])
        self.assertEqual(len(notifications), 2)
        self.assertTrue(all(url + '/exam/planning/' in item.body_html for item in notifications))

    def test_localhost_http_allowed(self):
        self._check_local_http_publication('http://localhost:8069')

    def test_loopback_http_allowed(self):
        self._check_local_http_publication('http://127.0.0.1:8069')

    def test_missing_email_blocks_publication(self):
        self.inv2.email = False
        self.session.with_user(self.manager).action_validate_planning()
        with self.assertRaises(UserError), self.cr.savepoint():
            self.session.with_user(self.manager).action_publish_planning()
        self.assertFalse(self.env['exam.notification'].sudo().search([('session_id', '=', self.session.id)]))

    def test_sent_status_records_date(self):
        self._publish()
        notification = self.env['exam.notification'].sudo().search([
            ('session_id', '=', self.session.id), ('invigilator_id', '=', self.inv1.id),
        ], limit=1)
        notification.mail_id.sudo().write({'state': 'sent'})
        self.assertEqual(notification.status, 'sent')
        self.assertTrue(notification.sent_at)
        sent_at = notification.sent_at
        notification.mail_id.sudo().unlink()
        notification.invalidate_recordset(['mail_id', 'status'])
        self.assertEqual(notification.status, 'sent')
        self.assertEqual(notification.sent_at, sent_at)

    def test_unauthorized_email_deletion_does_not_change_history(self):
        self._publish()
        notification = self.env['exam.notification'].sudo().search([
            ('session_id', '=', self.session.id), ('invigilator_id', '=', self.inv1.id),
        ], limit=1)
        before = notification.last_known_status
        with self.assertRaises(AccessError), self.cr.savepoint():
            notification.mail_id.with_user(self.reader).unlink()
        self.assertEqual(notification.last_known_status, before)
        self.assertEqual(notification.status, 'outgoing')

    def test_secret_link_only_allows_latest_notification(self):
        self._publish()
        history = self.env['exam.notification'].sudo().search([
            ('session_id', '=', self.session.id), ('invigilator_id', '=', self.inv1.id),
        ], limit=1)
        old_token = history.access_token

        class FakeRequest:
            env = self.env

            @staticmethod
            def make_response(body, headers):
                return Response(body, headers=headers)

        with patch.object(exam_planning, 'request', FakeRequest()):
            controller = exam_planning.ExamPlanningController()
            response = controller.individual_planning(old_token)
            body, headers = response.get_data(as_text=True), response.headers
            self.assertIn('Salle A', body)
            self.assertNotIn('Salle B', body)
            self.assertIn('Matière', body)
            self.assertIn('Télécharger le PDF', body)
            self.assertNotIn('Consulter mon planning individuel', body)
            self.assertEqual(headers['Cache-Control'], 'no-store, private')
            self.exam.subject_id.name = 'Matière modifiée'
            self.assertIn('Matière', controller.individual_planning(old_token).get_data(as_text=True))
            self.assertNotIn('Matière modifiée', controller.individual_planning(old_token).get_data(as_text=True))
            with patch.object(type(self.env['ir.actions.report']), '_run_pdf_engine_without_processing', return_value=b'%PDF-test') as render_pdf:
                pdf = controller.individual_planning_pdf(old_token)
                self.assertEqual(pdf.data, b'%PDF-test')
                pdf_html = render_pdf.call_args.args[1][0]
                self.assertIn('Matière', pdf_html)
                self.assertNotIn('Matière modifiée', pdf_html)
                self.assertIn('Salle A', pdf_html)
                self.assertNotIn('Salle B', pdf_html)
            with self.assertRaises(NotFound):
                controller.individual_planning('lien-invalide')
            self.room1.name = 'Nouvelle salle'
            self._publish()
            with self.assertRaises(NotFound):
                controller.individual_planning(old_token)
            latest = self.env['exam.notification'].sudo().search([
                ('session_id', '=', self.session.id), ('invigilator_id', '=', self.inv1.id),
            ], order='id desc', limit=1)
            self.assertIn('Nouvelle salle', controller.individual_planning(latest.access_token).get_data(as_text=True))


class TestExamPublicationHTTP(HttpCase, TestExamPublication):
    def test_secret_link_over_http(self):
        self._publish()
        notification = self.env['exam.notification'].sudo().search([
            ('session_id', '=', self.session.id), ('invigilator_id', '=', self.inv1.id),
        ], limit=1)
        old_token = notification.access_token
        response = self.url_open('/exam/planning/' + old_token)
        self.assertEqual(response.status_code, 200)
        self.assertIn('Salle A', response.text)
        self.assertNotIn('Salle B', response.text)
        self.assertIn('Matière', response.text)
        self.assertIn('Télécharger le PDF', response.text)
        self.assertNotIn('Consulter mon planning individuel', response.text)
        self.assertIn('no-store', response.headers.get('Cache-Control', ''))
        self.assertEqual(self.url_open('/exam/planning/lien-invalide').status_code, 404)
        self.assertEqual(self.url_open('/exam/planning/lien-invalide/pdf').status_code, 404)
        pdf = self.url_open('/exam/planning/' + old_token + '/pdf')
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.headers.get('Content-Type'), 'application/pdf')
        self.assertTrue(pdf.content.startswith(b'%PDF-'))
        self.assertIn('no-store', pdf.headers.get('Cache-Control', ''))
        self.room1.name = 'Salle modifiée'
        self.session.with_user(self.manager).action_validate_planning()
        still_published = self.url_open('/exam/planning/' + old_token)
        self.assertEqual(still_published.status_code, 200)
        self.assertIn('Salle A', still_published.text)
        self.assertNotIn('Salle modifiée', still_published.text)
        self.session.with_user(self.manager).action_publish_planning()
        self.assertEqual(self.url_open('/exam/planning/' + old_token).status_code, 404)
        self.assertEqual(self.url_open('/exam/planning/' + old_token + '/pdf').status_code, 404)
        latest = self.env['exam.notification'].sudo().search([
            ('session_id', '=', self.session.id), ('invigilator_id', '=', self.inv1.id),
        ], order='id desc', limit=1)
        self.assertIn('Salle modifiée', self.url_open('/exam/planning/' + latest.access_token).text)

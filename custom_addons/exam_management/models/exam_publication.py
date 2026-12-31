import json
import logging
import secrets
from functools import partial
from urllib.parse import urlsplit

from markupsafe import Markup, escape

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import email_normalize


_logger = logging.getLogger(__name__)


def _send_publication_emails(registry, mail_ids):
    """Send only committed publication mails, independently and at most once concurrently."""
    for mail_id in mail_ids:
        try:
            with registry.cursor() as cr:
                # The scheduler or a later publication may already be processing this mail.
                cr.execute("SELECT id FROM mail_mail WHERE id = %s AND state = 'outgoing' FOR UPDATE SKIP LOCKED", [mail_id])
                if cr.fetchone():
                    env = api.Environment(cr, SUPERUSER_ID, {})
                    env['mail.mail'].browse(mail_id).send(raise_exception=False)
        except Exception:
            # The publication is already committed; leave unexpected failures for the queue.
            _logger.exception('Échec du traitement immédiat de la notification email %s', mail_id)


class ExamInvigilatorUser(models.Model):
    _inherit = 'exam.invigilator'

    user_id = fields.Many2one('res.users', string='Utilisateur Odoo', ondelete='set null',
                              help='Utilisateur à notifier dans la messagerie interne.')


class ExamSessionPublication(models.Model):
    _inherit = 'exam.session'

    instructions = fields.Text(string='Consignes de surveillance')
    validated_snapshot = fields.Text(readonly=True, copy=False, groups='exam_management.group_exam_manager')
    published_snapshot = fields.Text(readonly=True, copy=False, groups='exam_management.group_exam_manager')
    publication_revision = fields.Integer(readonly=True, copy=False, default=0)
    has_unvalidated_changes = fields.Boolean(string='Planning modifié depuis la validation',
                                              compute='_compute_unvalidated_changes',
                                              groups='exam_management.group_exam_manager')
    notification_ids = fields.One2many('exam.notification', 'session_id', string='Historique des notifications',
                                       groups='exam_management.group_exam_manager')

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get('state', 'draft') != 'draft' or
               {'validated_snapshot', 'published_snapshot', 'publication_revision'} & vals.keys()
               for vals in vals_list):
            raise AccessError('Une session doit être créée en brouillon.')
        vals_list = [dict(vals, state='draft', validated_snapshot=False,
                          published_snapshot=False, publication_revision=0) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if {'state', 'validated_snapshot', 'published_snapshot', 'publication_revision'} & vals.keys():
            raise AccessError('Utilisez les actions de validation et de publication du planning.')
        if {'name', 'instructions', 'date_start', 'date_end', 'academic_year', 'session_type', 'semester'} & vals.keys():
            self.env['exam.planning.lock']._serialize()
        return super().write(vals)

    def _require_manager(self):
        if not self.env.user.has_group('exam_management.group_exam_manager'):
            raise AccessError('Cette action est réservée aux responsables des examens.')
        self.check_access('write')

    @api.depends(
        'validated_snapshot', 'name', 'planning_timezone', 'academic_year', 'session_type',
        'semester', 'date_start', 'date_end', 'instructions', 'exam_ids',
        'exam_ids.name', 'exam_ids.subject_id', 'exam_ids.exam_type', 'exam_ids.program',
        'exam_ids.level', 'exam_ids.semester', 'exam_ids.responsible_id',
        'exam_ids.timeslot_id', 'exam_ids.timeslot_id.date', 'exam_ids.timeslot_id.hour_start',
        'exam_ids.timeslot_id.hour_end', 'exam_ids.group_ids', 'exam_ids.student_count',
        'exam_ids.duration_minutes', 'exam_ids.required_room_type', 'exam_ids.room_assignment_ids',
        'exam_ids.room_assignment_ids.room_id', 'exam_ids.room_assignment_ids.room_id.name',
        'exam_ids.room_assignment_ids.room_id.capacity', 'exam_ids.room_assignment_ids.student_count',
        'exam_ids.room_assignment_ids.invigilator_ids', 'exam_ids.room_assignment_ids.invigilator_ids.name',
        'exam_ids.room_assignment_ids.invigilator_ids.first_name',
        'exam_ids.room_assignment_ids.invigilator_ids.registration_number',
        'exam_ids.room_assignment_ids.invigilator_ids.email', 'exam_ids.room_assignment_ids.invigilator_ids.user_id',
    )
    def _compute_unvalidated_changes(self):
        for session in self:
            current = json.dumps(session._capture_planning(), sort_keys=True, ensure_ascii=False)
            session.has_unvalidated_changes = bool(session.validated_snapshot and session.validated_snapshot != current)

    @staticmethod
    def _hour(value):
        minutes = round(value * 60)
        return f'{minutes // 60:02d}:{minutes % 60:02d}'

    def _capture_planning(self):
        self.ensure_one()
        participants = {}
        exams = []
        for exam in self.exam_ids.sorted(key=lambda item: item.id):
            slot = exam.timeslot_id
            lines = []
            for assignment in exam.room_assignment_ids.sorted(key=lambda item: item.id):
                invigilators = assignment.with_context(active_test=False).invigilator_ids.sorted(key=lambda item: item.id)
                lines.append({'room': assignment.room_id.id, 'room_name': assignment.room_id.name,
                              'capacity': assignment.room_id.capacity, 'count': assignment.student_count,
                              'invigilators': invigilators.ids})
                for invigilator in invigilators:
                    entry = participants.setdefault(str(invigilator.id), {
                        'name': invigilator.display_name, 'email': invigilator.email or '',
                        'user_id': invigilator.user_id.id or False, 'items': [],
                    })
                    entry['items'].append({
                        'exam_id': exam.id, 'exam': exam.name, 'room': assignment.room_id.name,
                        'date': fields.Date.to_string(slot.date) if slot else '',
                        'start': self._hour(slot.hour_start) if slot else '',
                        'end': self._hour(slot.hour_end) if slot else '',
                        'timezone': self.planning_timezone,
                    })
            exams.append({'id': exam.id, 'name': exam.name, 'subject': exam.subject_id.id,
                          'exam_type': exam.exam_type, 'program': exam.program, 'level': exam.level,
                          'semester': exam.semester, 'responsible': exam.responsible_id.id,
                          'slot': slot.id or False,
                          'slot_date': fields.Date.to_string(slot.date) if slot else '',
                          'start': slot.hour_start if slot else False, 'end': slot.hour_end if slot else False,
                          'groups': sorted(exam.group_ids.ids), 'student_count': exam.student_count,
                          'duration': exam.duration_minutes, 'required_type': exam.required_room_type or '',
                          'assignments': lines})
        for entry in participants.values():
            entry['items'].sort(key=lambda item: (item['date'], item['start'], item['exam_id'], item['room']))
        return {'session': self.name, 'timezone': self.planning_timezone,
                'academic_year': self.academic_year, 'session_type': self.session_type,
                'semester': self.semester, 'date_start': fields.Date.to_string(self.date_start),
                'date_end': fields.Date.to_string(self.date_end),
                'instructions': self.instructions or '', 'exams': exams, 'participants': participants}

    def _check_publishable(self):
        self.ensure_one()
        if not self.exam_ids:
            raise ValidationError('La session ne contient aucun examen à valider.')
        if any(exam.planning_state != 'planned' for exam in self.exam_ids):
            raise ValidationError('Tous les examens doivent être planifiés avant la validation.')
        self.exam_ids._check_business_constraints(require_complete=True)

    def action_validate_planning(self):
        self._require_manager()
        for session in self:
            self.env['exam.planning.lock']._serialize()
            session._check_publishable()
            snapshot = json.dumps(session._capture_planning(), sort_keys=True, ensure_ascii=False)
            super(ExamSessionPublication, session).write({'state': 'validated', 'validated_snapshot': snapshot})
        return True

    def _changes_to_notify(self, current):
        self.ensure_one()
        previous = json.loads(self.published_snapshot) if self.published_snapshot else {}
        old = previous.get('participants', {})
        new = current['participants']
        changed = []
        for key in sorted(set(old) | set(new), key=int):
            before, after = old.get(key), new.get(key)
            before_content = (before or {}).get('items', [])
            after_content = (after or {}).get('items', [])
            content_changed = (before_content != after_content or
                               (after and before and (previous.get('instructions') != current['instructions']
                                or previous.get('session') != current['session'])))
            if content_changed:
                details = dict(after or before)
                if not after:
                    invigilator = self.env['exam.invigilator'].sudo().with_context(active_test=False).browse(int(key)).exists()
                    if invigilator:
                        details['name'] = invigilator.display_name
                        details['email'] = invigilator.email or ''
                        details['user_id'] = invigilator.user_id.id or False
                details['items'] = after_content
                changed.append((int(key), details))
        return changed

    @staticmethod
    def _render_content(session_name, instructions, recipient, url):
        parts = [Markup('<p>Bonjour %s,</p>') % escape(recipient['name']),
                 Markup('<p>Planning de surveillance : <strong>%s</strong>.</p>') % escape(session_name)]
        if recipient['items']:
            parts.append(Markup('<ul>'))
            for item in recipient['items']:
                parts.append(Markup('<li>%s, %s–%s (%s) : %s — salle %s</li>') % (
                    escape(item['date']), escape(item['start']), escape(item['end']),
                    escape(item['timezone']), escape(item['exam']), escape(item['room'])))
            parts.append(Markup('</ul>'))
        else:
            parts.append(Markup('<p>Vous n’avez plus de surveillance affectée pour cette session.</p>'))
        if instructions:
            parts.append(Markup('<p>Consignes : %s</p>') % escape(instructions).replace('\n', Markup('<br/>')))
        parts.append(Markup('<p><a href="%s">Consulter mon planning individuel</a></p>') % escape(url))
        return Markup('').join(parts)

    def action_preview_notifications(self):
        self.ensure_one()
        self._require_manager()
        current = self._capture_planning()
        previews = self.env['exam.notification.preview']
        for invigilator_id, recipient in self._changes_to_notify(current):
            previews |= previews.create({
                'session_id': self.id, 'recipient_name': recipient['name'], 'email': recipient['email'],
                'body_html': self._render_content(self.name, self.instructions or '', recipient,
                                                  'https://exemple.invalid/lien-personnel'),
            })
        return {'type': 'ir.actions.act_window', 'name': 'Aperçu des notifications',
                'res_model': 'exam.notification.preview', 'view_mode': 'list,form',
                'domain': [('id', 'in', previews.ids)], 'target': 'current'}

    def action_publish_planning(self):
        self._require_manager()
        new_mail_ids = []
        for session in self:
            self.env['exam.planning.lock']._serialize()
            if session.state != 'validated' or not session.validated_snapshot:
                raise UserError('Validez le planning avant sa publication.')
            session._check_publishable()
            current = session._capture_planning()
            serialized = json.dumps(current, sort_keys=True, ensure_ascii=False)
            if serialized != session.validated_snapshot:
                raise UserError('Le planning a changé depuis sa validation. Validez-le à nouveau.')
            revision = session.publication_revision + 1
            base_url = self.env['ir.config_parameter'].sudo().get_str('web.base.url', '').rstrip('/')
            try:
                parsed_url = urlsplit(base_url)
                _ = parsed_url.port  # Reject invalid ports.
                valid_url = (
                    parsed_url.hostname
                    and parsed_url.username is None and parsed_url.password is None
                    and not any(char.isspace() or ord(char) < 32 for char in base_url)
                    and not any(char in base_url for char in ('\\', '?', '#'))
                    and (parsed_url.scheme == 'https' or (
                        parsed_url.scheme == 'http' and parsed_url.hostname in ('localhost', '127.0.0.1')
                    ))
                )
            except ValueError:
                valid_url = False
            if not valid_url:
                raise UserError('Configurez une URL HTTPS valide dans web.base.url ; HTTP est autorisé uniquement pour localhost et 127.0.0.1.')
            changes = session._changes_to_notify(current)
            for _invigilator_id, recipient in changes:
                if not recipient['email'] or not email_normalize(recipient['email']):
                    raise UserError('Renseignez un email professionnel valide pour « %s » avant la publication.' % recipient['name'])
            for invigilator_id, recipient in changes:
                previous_mails = self.env['exam.notification'].sudo().search([
                    ('session_id', '=', session.id), ('invigilator_id', '=', invigilator_id),
                    ('mail_id.state', '=', 'outgoing'),
                ]).mapped('mail_id')
                if previous_mails:
                    previous_mails.write({'state': 'cancel'})
                token = secrets.token_urlsafe(32)
                url = f'{base_url}/exam/planning/{token}'
                record = self.env['exam.notification'].sudo().create({
                    'session_id': session.id, 'invigilator_id': invigilator_id,
                    'recipient_name': recipient['name'], 'email': recipient['email'],
                    'revision': revision, 'access_token': token,
                    'body_html': session._render_content(session.name, session.instructions or '', recipient, url),
                })
                mail_id = self.env.ref('exam_management.mail_template_exam_planning').sudo().send_mail(
                    record.id, force_send=False,
                    email_values={'email_to': recipient['email'], 'auto_delete': False,
                                  'body_html': record.body_html},
                )
                record.mail_id = mail_id
                new_mail_ids.append(mail_id)
                if recipient.get('user_id'):
                    user = self.env['res.users'].sudo().browse(recipient['user_id']).exists()
                    if user and user.active and user.partner_id:
                        message = self.env['mail.message'].sudo().create({
                            'message_type': 'user_notification', 'subject': 'Planning de surveillance',
                            'body': record.body_html, 'partner_ids': [(4, user.partner_id.id)],
                        })
                        self.env['mail.notification'].sudo().create({
                            'mail_message_id': message.id, 'res_partner_id': user.partner_id.id,
                            'notification_type': 'inbox', 'notification_status': 'sent',
                        })
                        record.internal_message_id = message.id
            # Keep display labels in the published snapshot without changing validation semantics.
            subjects = {exam.id: exam.subject_id.name for exam in session.exam_ids}
            for exam_data in current['exams']:
                exam_data['subject_name'] = subjects.get(exam_data['id']) or ''
            published = json.dumps(current, sort_keys=True, ensure_ascii=False)
            super(ExamSessionPublication, session).write({
                'state': 'published', 'published_snapshot': published, 'publication_revision': revision,
            })
        if new_mail_ids:
            self.env.cr.postcommit.add(partial(_send_publication_emails, self.env.registry, tuple(new_mail_ids)))
        return True


class ExamNotification(models.Model):
    _name = 'exam.notification'
    _description = 'Historique des notifications de planning'
    _order = 'id desc'

    session_id = fields.Many2one('exam.session', string='Session', required=True, ondelete='restrict')
    invigilator_id = fields.Many2one('exam.invigilator', string='Intervenant', required=True, ondelete='restrict')
    recipient_name = fields.Char(string='Destinataire', required=True)
    email = fields.Char(string='Email')
    revision = fields.Integer(string='Révision', required=True)
    access_token = fields.Char(required=True, copy=False, groups='exam_management.group_exam_manager')
    body_html = fields.Html(string='Message', readonly=True)
    mail_id = fields.Many2one('mail.mail', string='Email en file', readonly=True, ondelete='set null')
    internal_message_id = fields.Many2one('mail.message', string='Notification interne', readonly=True, ondelete='set null')
    queued_at = fields.Datetime(string='Date de création', default=fields.Datetime.now, readonly=True)
    sent_at = fields.Datetime(string='Date d’envoi', readonly=True)
    last_known_status = fields.Selection(
        [('missing', 'Email absent'), ('outgoing', 'En attente'), ('sent', 'Envoyé'),
         ('exception', 'Échec'), ('cancel', 'Annulé')],
        string='Dernier statut connu', default='missing', readonly=True, copy=False,
    )
    status = fields.Selection([('missing', 'Email absent'), ('outgoing', 'En attente'), ('sent', 'Envoyé'),
                               ('exception', 'Échec'), ('cancel', 'Annulé')],
                              string='Statut email', compute='_compute_status', compute_sudo=True)
    _revision_unique = models.Constraint('UNIQUE(session_id, invigilator_id, revision)',
                                          'Une notification existe déjà pour cette révision.')
    _token_unique = models.Constraint('UNIQUE(access_token)', 'Le lien personnel doit être unique.')

    @api.depends('mail_id', 'mail_id.state', 'last_known_status')
    def _compute_status(self):
        for notification in self:
            notification.status = notification.mail_id.state if notification.mail_id else (notification.last_known_status or 'missing')


class ExamNotificationPreview(models.TransientModel):
    _name = 'exam.notification.preview'
    _description = 'Aperçu des notifications de planning'

    session_id = fields.Many2one('exam.session', required=True)
    recipient_name = fields.Char(string='Destinataire')
    email = fields.Char(string='Email')
    body_html = fields.Html(string='Aperçu', readonly=True)


class ExamMailMail(models.Model):
    _inherit = 'mail.mail'

    def write(self, vals):
        result = super().write(vals)
        state = vals.get('state')
        if state in ('outgoing', 'sent', 'exception', 'cancel'):
            notifications = self.env['exam.notification'].sudo().search([('mail_id', 'in', self.ids)])
            notifications.write({'last_known_status': state})
            if state == 'sent':
                notifications.filtered(lambda notification: not notification.sent_at).write({
                    'sent_at': fields.Datetime.now(),
                })
        return result

    def unlink(self):
        self.check_access('unlink')
        notifications = self.env['exam.notification'].sudo().search([('mail_id', 'in', self.ids)])
        for notification in notifications:
            state = notification.mail_id.state
            if state in ('outgoing', 'sent', 'exception', 'cancel'):
                notification.last_known_status = state
        return super().unlink()

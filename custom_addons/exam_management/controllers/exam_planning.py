import json
from datetime import date

from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import request


_PRIVATE_HEADERS = [
    ('Cache-Control', 'no-store, private'),
    ('Referrer-Policy', 'no-referrer'),
    ('X-Robots-Tag', 'noindex, nofollow'),
    ('X-Content-Type-Options', 'nosniff'),
]


def _french_date(value):
    try:
        return date.fromisoformat(value).strftime('%d/%m/%Y')
    except (TypeError, ValueError):
        return value or '—'


class ExamPlanningController(http.Controller):
    def _published_planning(self, token):
        notifications = request.env['exam.notification'].sudo()
        record = notifications.search([('access_token', '=', token)], limit=1)
        if not record:
            raise NotFound()
        latest = notifications.search([
            ('session_id', '=', record.session_id.id),
            ('invigilator_id', '=', record.invigilator_id.id),
        ], order='id desc', limit=1)
        if latest != record or not record.session_id.published_snapshot:
            raise NotFound()
        try:
            snapshot = json.loads(record.session_id.published_snapshot)
            participant = snapshot.get('participants', {}).get(str(record.invigilator_id.id), {})
            exams = {exam['id']: exam for exam in snapshot.get('exams', [])}
            items = [{
                'date': _french_date(item.get('date')),
                'start': item.get('start') or '—', 'end': item.get('end') or '—',
                'exam': item.get('exam') or '—', 'room': item.get('room') or '—',
                'subject': exams.get(item.get('exam_id'), {}).get('subject_name') or 'Non disponible',
            } for item in participant.get('items', [])]
        except (ValueError, TypeError, KeyError, AttributeError):
            raise NotFound() from None
        return {
            'name': participant.get('name') or record.recipient_name,
            'session': snapshot.get('session') or 'Session d’examens',
            'academic_year': snapshot.get('academic_year') or '—',
            'semester': snapshot.get('semester') or '—',
            'date_start': _french_date(snapshot.get('date_start')),
            'date_end': _french_date(snapshot.get('date_end')),
            'timezone': snapshot.get('timezone') or '—',
            'instructions': snapshot.get('instructions') or '',
            'items': items,
        }

    @http.route('/exam/planning/<string:token>', type='http', auth='public', methods=['GET'], website=True)
    def individual_planning(self, token, **kwargs):
        planning = self._published_planning(token)
        body = request.env['ir.qweb'].sudo()._render('exam_management.public_individual_planning', {
            'planning': planning, 'pdf_url': '/exam/planning/%s/pdf' % token,
        })
        return request.make_response(str(body), headers=[
            ('Content-Type', 'text/html; charset=utf-8'),
            ('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"),
            *_PRIVATE_HEADERS,
        ])

    @http.route('/exam/planning/<string:token>/pdf', type='http', auth='public', methods=['GET'], website=True)
    def individual_planning_pdf(self, token, **kwargs):
        planning = self._published_planning(token)
        html = request.env['ir.qweb'].sudo()._render('exam_management.public_individual_planning_pdf', {
            'planning': planning,
        })
        reports = request.env['ir.actions.report'].sudo()
        pdf = reports._run_pdf_engine_without_processing(reports._get_pdf_engine(), [str(html)])
        return request.make_response(pdf, headers=[
            ('Content-Type', 'application/pdf'),
            ('Content-Disposition', 'attachment; filename="planning-individuel.pdf"'),
            *_PRIVATE_HEADERS,
        ])

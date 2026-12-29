from markupsafe import Markup
from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import request


class ExamPlanningController(http.Controller):
    @http.route('/exam/planning/<string:token>', type='http', auth='public', methods=['GET'], website=True)
    def individual_planning(self, token, **kwargs):
        notifications = request.env['exam.notification'].sudo()
        record = notifications.search([('access_token', '=', token)], limit=1)
        if not record:
            raise NotFound()
        latest = notifications.search([
            ('session_id', '=', record.session_id.id),
            ('invigilator_id', '=', record.invigilator_id.id),
        ], order='id desc', limit=1)
        if latest != record:
            raise NotFound()
        page = Markup('<!doctype html><html lang="fr"><head><meta charset="utf-8"/>')
        page += Markup('<meta name="robots" content="noindex,nofollow"/><title>Planning individuel</title></head><body>')
        page += Markup(record.body_html or '')
        page += Markup('</body></html>')
        return request.make_response(str(page), headers=[
            ('Content-Type', 'text/html; charset=utf-8'),
            ('Cache-Control', 'no-store, private'),
            ('Referrer-Policy', 'no-referrer'),
            ('X-Robots-Tag', 'noindex, nofollow'),
            ('X-Content-Type-Options', 'nosniff'),
        ])

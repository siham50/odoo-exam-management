from lxml import etree

from odoo.tests import TransactionCase


class TestExamFormViews(TransactionCase):
    def test_planning_action_uses_dedicated_views(self):
        action = self.env.ref('exam_management.action_exam_planning')
        self.assertEqual(action.res_model, 'exam.exam')
        views = {mode: view_id for view_id, mode in action.views}
        for mode, xml_id in (
            ('list', 'view_exam_planning_list'),
            ('calendar', 'view_exam_planning_calendar'),
            ('form', 'view_exam_exam_form_planning'),
        ):
            view = self.env.ref('exam_management.' + xml_id)
            self.assertEqual(views[mode], view.id)
            arch = etree.fromstring(view.get_combined_arch())
            self.assertEqual(arch.get('create'), 'false')
            self.assertEqual(arch.get('delete'), 'false')

    def test_forms_separate_academic_and_planning_fields(self):
        default_form = self.env['exam.exam'].get_view(view_type='form')
        self.assertEqual(default_form['id'], self.env.ref('exam_management.view_exam_exam_form').id)
        academic = etree.fromstring(self.env.ref(
            'exam_management.view_exam_exam_form').get_combined_arch())
        planning = etree.fromstring(self.env.ref(
            'exam_management.view_exam_exam_form_planning').get_combined_arch())
        self.assertFalse(academic.xpath('//field[@name="room_assignment_ids"]'))
        self.assertTrue(academic.xpath('//field[@name="required_room_type"]'))
        self.assertEqual(academic.xpath('//field[@name="timeslot_id"]')[0].get('invisible'), '1')
        for name in ('name', 'subject_id', 'session_id', 'group_ids', 'student_count',
                     'program', 'level', 'semester', 'duration_minutes', 'responsible_id'):
            self.assertEqual(planning.xpath('//field[@name="%s"]' % name)[0].get('readonly'), '1')
        self.assertNotEqual(planning.xpath('//field[@name="timeslot_id"]')[0].get('readonly'), '1')
        self.assertTrue(planning.xpath('//field[@name="room_assignment_ids"]//field[@name="invigilator_ids"]'))
        self.assertTrue(planning.xpath('//button[@name="action_check_planning"]'))

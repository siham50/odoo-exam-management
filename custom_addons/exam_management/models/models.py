# from odoo import models, fields, api


# class exam_management(models.Model):
#     _name = 'exam_management.exam_management'
#     _description = 'exam_management.exam_management'

#     name = fields.Char()
#     value = fields.Integer()
#     value2 = fields.Float(compute="_value_pc", store=True)
#     description = fields.Text()
#
#     @api.depends('value')
#     def _value_pc(self):
#         for record in self:
#             record.value2 = float(record.value) / 100


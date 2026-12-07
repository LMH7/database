from django.core.management.base import BaseCommand
from django.db import transaction
from village import models as m
from village.services import sync_person,sync_household_flags,audit

class Command(BaseCommand):
    help='升级后补齐派生台账和家庭身份，不覆盖既有医保/保障资格，不重写审计历史。'
    @transaction.atomic
    def handle(self,*args,**options):
        for person in m.Person.objects.select_related('household').all():sync_person(person,None,None,{})
        for h in m.Household.objects.all():sync_household_flags(h.pk)
        audit(None,'检查并补齐档案关联',reason='补齐党员名册、年度医保待核实记录、民政标签台账及家庭身份')
        self.stdout.write('档案关联已核对；原有参保和保障状态未被覆盖。')

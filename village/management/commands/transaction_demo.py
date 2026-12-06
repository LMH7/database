import json
import uuid
from datetime import date
from django.core.management.base import BaseCommand
from django.core.exceptions import ValidationError
from village import models as m
from village.services import create_household
from village.validators import make_identity

class Command(BaseCommand):
    help='验证新增一户中途失败不留下半户；成功案例保留为演示数据。'
    def handle(self,*args,**opts):
        before=(m.Household.objects.count(),m.Person.objects.count());user=m.User.objects.first()
        data={'grid':m.Grid.objects.first(),'group':m.VillagerGroup.objects.first(),'drum':'仁','address':'事务实验地址'}
        person={'name':'事务实验户主','sex':'M','identity':make_identity(888,date(1986,9,12)),'birth_date':date(1986,9,12)}
        if m.Person.all_objects.filter(identity=person['identity']).exists():self.stdout.write('成功案例已存在；重复实验请在独立数据库运行。');return
        try:create_household(data,person,user,uuid.uuid4(),fail=True)
        except ValidationError:pass
        after_fail=(m.Household.objects.count(),m.Person.objects.count());assert before==after_fail
        h=create_household(data,person,user,uuid.uuid4());after_success=(m.Household.objects.count(),m.Person.objects.count())
        assert after_success==(before[0]+1,before[1]+1)
        from pathlib import Path
        result={'before':before,'after_injected_failure':after_fail,'after_success':after_success,'head_in_same_household':h.head.household_id==h.pk,'rollback_verified':True}
        Path('docs').mkdir(exist_ok=True);Path('docs/transaction-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');self.stdout.write(str(result))

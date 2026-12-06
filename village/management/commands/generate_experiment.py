import random
from datetime import date,timedelta
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from village import models as m
from village.validators import make_identity

class Command(BaseCommand):
    help='生成可重复的性能数据，不删除已有记录；默认1000户5000人10000条业务。'
    def add_arguments(self,p):
        p.add_argument('--households',type=int,default=1000);p.add_argument('--people',type=int,default=5000);p.add_argument('--records',type=int,default=10000)
    @transaction.atomic
    def handle(self,*args,**o):
        nh,np,nr=o['households'],o['people'],o['records']
        if nh<1 or np<nh or nr<1 or nh>10000 or np>100000 or nr>500000:raise CommandError('请使用合理规模，人数不得少于户数。')
        user=m.User.objects.first();grid=m.Grid.objects.order_by('code').first();group=m.VillagerGroup.objects.first()
        if not user or not grid or not group:raise CommandError('先初始化基础配置和账号。')
        if m.Household.objects.filter(code__startswith='PERF-').exists():self.stdout.write('实验数据已存在，未重复生成。扩大规模请使用独立实验数据库。');return
        rng=random.Random(20261206);grids=list(m.Grid.objects.all());groups=list(m.VillagerGroup.objects.all())
        households=[m.Household(code=f'PERF-{i:06}',grid=grids[i%len(grids)],group=groups[i%len(groups)],drum='仁义礼智信'[i%5],address=f'性能实验地址{i}') for i in range(nh)]
        m.Household.all_objects.bulk_create(households,batch_size=1000)
        people=[]
        for i in range(np):
            born=date(1940,1,1)+timedelta(days=(i*31)%28000)
            people.append(m.Person(name=f'实验村民{i:06}',sex='M' if i%2 else 'F',identity=make_identity(i+300, born),birth_date=born,household=households[i%nh],relation='户主' if i<nh else '子女',change_date=date(2026,1,1)))
        m.Person.all_objects.bulk_create(people,batch_size=1000)
        for i,h in enumerate(households):h.head=people[i]
        m.Household.all_objects.bulk_update(households,['head'],batch_size=500)
        records=[m.Business(person=people[i%np],category='重点人员走访' if i%50==0 else ['证明咨询','救助申请','一般登记'][i%3],date=date(2024,1,1)+timedelta(days=rng.randrange(1060)),description=f'可复现实验业务记录{i:07}',handler=user) for i in range(nr)]
        m.Business.all_objects.bulk_create(records,batch_size=1000)
        self.stdout.write(self.style.SUCCESS(f'新增 {nh}户 / {np}人 / {nr}条业务；全部为模拟。'))

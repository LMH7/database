import os
import uuid
from datetime import date,timedelta
from decimal import Decimal
from io import BytesIO
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from django.core.files.base import ContentFile
from django.utils import timezone
from PIL import Image,ImageDraw
from village import models as m
from village.validators import make_identity
from village.services import create_household,audit,generate_tasks

class Command(BaseCommand):
    help='创建可重复执行的模拟村务数据；不重置或覆盖已有业务数据。'
    def add_arguments(self,parser):
        parser.add_argument('--password',default=os.getenv('DEMO_PASSWORD'))
        parser.add_argument('--production-admin',action='store_true',help='只创建预置超级管理员，不生成演示数据')
    @transaction.atomic
    def handle(self,*args,**opts):
        password=opts['password']
        if not password:raise CommandError('通过 --password 或 DEMO_PASSWORD 指定初始密码，至少10位。')
        from django.contrib.auth.password_validation import validate_password
        validate_password(password)
        superuser,created=m.User.objects.get_or_create(username='secretary',defaults={'display_name':'村党委书记','position':'党委书记','role':'super','must_change_password':True})
        if created:superuser.set_password(password);superuser.save();audit(superuser,'部署预置超级管理员',superuser)
        if opts['production_admin']:
            self.stdout.write('已创建或保留 secretary 账号；没有创建演示业务。');return
        operator,created=m.User.objects.get_or_create(username='cadre',defaults={'display_name':'演示村干部','position':'村务干部','role':'admin','must_change_password':True})
        if created:operator.set_password(password);operator.save();audit(superuser,'开通演示管理员',operator)
        if m.Household.all_objects.exists():self.stdout.write('已有家庭档案，保留现有数据，跳过演示业务初始化。');return
        today=timezone.localdate();branches=[];grids=[];groups=[]
        for i in range(5):
            branches.append(m.Branch.objects.create(name=f'示例第{i+1}党支部'))
        for i in range(32):grids.append(m.Grid.objects.create(code=f'{i+1:02d}',name=f'示例第{i+1}网格',branch=branches[i%5]))
        hamlets=[m.Hamlet.objects.create(name=x) for x in ['肇兴上寨','肇兴中寨','肇兴寨','己伦寨','归杩寨']]
        for i in range(30):groups.append(m.VillagerGroup.objects.create(name=f'示例第{i+1}村民组',hamlet=hamlets[i%5]))
        tags=[]
        for name in ['低保对象','特困供养','防止返贫监测对象','边缘易致贫户','残疾人','退役军人','留守儿童','独居老人','建档立卡脱贫人口']:
            tags.append(m.Tag.objects.create(name=name,welfare=name in ['低保对象','特困供养','防止返贫监测对象','边缘易致贫户'],interval='monthly' if name=='防止返贫监测对象' else 'quarterly'))
        people=[];households=[]
        for i in range(18):
            born=date(1960+i%30,1+i%12,3+i%20)
            h=create_household({'grid':grids[i%32],'group':groups[i%30],'drum':'仁义礼智信'[i%5],'address':f'演示地址 · {i+1}号','contact':f'1380000{i:04d}'},
                {'name':['吴','陆','潘','杨','石','龙'][i%6]+['明安','秀兰','国平'][i%3],'sex':'M' if i%2==0 else 'F','identity':make_identity(i,born),'birth_date':born},operator,uuid.uuid4())
            households.append(h);people.append(h.head)
            p=m.Person.objects.create(name=f'示例成员{i+1}',sex='F' if i%2==0 else 'M',identity=make_identity(i+100,date(1998,3,8)),birth_date=date(1998,3,8),household=h,relation='子女',phone=f'1390000{i:04d}',change_date=today)
            people.append(p);audit(operator,'新增演示成员',p)
            if i%3==0:
                h.head.tags.add(tags[0]);c=m.WelfareCase.objects.create(person=h.head,tag=tags[0],enrolled=today-timedelta(days=40),monthly_amount=650,cause='因病');audit(operator,'演示保障对象',c)
            if i%4==0:
                party=m.PartyProfile.objects.create(person=h.head,joined=date(2004,7,1),confirmed=date(2005,7,1),branch=branches[i%5],skills='消防安全,政策宣传')
                m.PartyAssignment.objects.create(profile=party,grid=grids[i],coverage=f'示例{i+1}至{i+3}号户')
                m.Pledge.objects.create(profile=party,year=today.year,content='每月参加村寨消防巡查，协助重点人员走访。',date=today)
                m.PartyDues.objects.create(profile=party,date=today,amount=20,period=f'{today:%Y-%m}')
            for p in [h.head,p]:
                ins=m.Insurance.objects.create(person=p,year=today.year,status='insured' if i%3 else 'uninsured',amount=400 if i%3 else 0,payment_status='已缴' if i%3 else '未缴',paid_date=today if i%3 else None)
            building=m.Building.objects.create(code=f'SY-{i+1:03}',name=f'示例房屋{i+1}',x=(i%6-2.5)*75,y=(i//6-1)*110,height=7+i%3*3)
            building.households.add(h)
        asset=m.Asset.objects.create(code='ZC-001',name='示例集体经营房',category='房屋',location='示例鼓楼旁',value=180000,status='出租',responsible='演示村干部')
        m.Asset.objects.create(code='ZC-002',name='示例闲置设备',category='设备设施',location='村委仓库',value=12000,status='闲置',status_since=today-timedelta(days=220),responsible='演示村干部')
        res=m.Resource.objects.create(code='ZY-001',name='示例集体林地',category='林地',quantity=45,ownership='村集体',usage='集体经营')
        contract=m.Contract.objects.create(code='HT-2026-001',asset=asset,tenant='示例经营主体',starts=today-timedelta(days=340),ends=today+timedelta(days=25),annual_amount=24000,next_due=today-timedelta(days=40))
        due=m.RentDue.objects.create(contract=contract,due_date=contract.next_due,amount=24000)
        from village.forms import model_form
        from village.services import persist
        receipt_form=model_form('receipts',{'due':due.pk,'date':str(today),'amount':'12000','notes':'示例部分收款'})
        if not receipt_form.is_valid():raise CommandError(str(receipt_form.errors))
        persist(receipt_form,operator)
        for kind in ['fire','safety']:
            for text in ['消防通道无堆放','灭火器压力正常','用电线路规范','用火用电符合要求']:m.ChecklistItem.objects.create(kind=kind,text=text)
        for i in range(7):
            kind='fire' if i<5 else 'safety'
            site=m.Site.objects.create(kind=kind,name=f'{"仁义礼智信"[i%5]}鼓楼巡查点' if kind=='fire' else f'示例民宿{i}',category='鼓楼' if kind=='fire' else '民宿',grid=grids[i],address='模拟位置 · 待村方核实',frequency='weekly',task_start=today-timedelta(days=15),responsible='演示负责人')
            inspection=m.Inspection.objects.create(site=site,date=today,result='hazard' if i==0 else 'normal',description='示例隐患：通道堆放杂物' if i==0 else '',deadline=today-timedelta(days=2) if i==0 else None,checklist=[{'item':'消防通道无堆放','result':'no' if i==0 else 'yes'}])
            inspection.inspectors.add(operator)
            if i==0:m.Hazard.objects.create(inspection=inspection,description=inspection.description,deadline=inspection.deadline)
            image=Image.new('RGB',(800,500),'#dce8df');draw=ImageDraw.Draw(image);draw.rectangle([160,130,630,410],fill='#baa886');draw.polygon([(130,150),(400,35),(660,150)],fill='#415e54');draw.text((30,460),'DEMO - village inspection sample - not a real site',fill='#203d33')
            buf=BytesIO();image.save(buf,'PNG')
            att=m.Attachment(model='inspection',object_id=inspection.pk,original_name=f'demo-inspection-{i}.png',category='消防巡查' if kind=='fire' else '安全生产检查',mime='image/png',uploader=operator,caption='程序绘制的演示图片，不是真实巡查现场')
            att.file.save(f'demo-{uuid.uuid4().hex}.png',ContentFile(buf.getvalue()));audit(operator,'演示图片归档',att)
        for title in ['居住证明','脱贫户证明','低保户证明','家庭经济困难证明','参军入伍政审证明（村级部分）','宅基地房屋情况证明','其他自定义证明']:
            m.CertificateTemplate.objects.create(name=title,body='{recipient}：\n\n兹有本村村民{name}，性别{sex}，身份证号{identity}，户编号{household}，住址{address}。\n\n本证明用途：{purpose}。\n\n【演示措辞，须经村方核准后使用】\n\n特此证明。',official=False)
        project=m.Project.objects.create(name='示例消防设施提升项目',category='基础设施',funds=120000,starts=today,ends=today+timedelta(days=90),responsible='演示负责人',progress=30)
        project.people.add(people[0])
        m.Business.objects.create(person=people[0],category='重点人员走访',date=today,description='演示走访记录',handler=operator)
        audit(operator,'初始化演示业务',reason='组织映射、身份、图像和地图均为模拟数据')
        generate_tasks(today)
        self.stdout.write(self.style.SUCCESS('演示数据已初始化。账号 secretary / cadre；初始密码采用命令参数，首次登录强制修改。'))

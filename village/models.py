from datetime import date
from decimal import Decimal
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from .validators import identity, phone, bank_account
from .choices import (RELATIONS, POLITICAL, EDUCATION, MARITAL, DISABILITY_TYPES,
                      DISABILITY_LEVELS, ETHNICITIES, PARTY_POLITICAL)

PROTECT = models.PROTECT
DRUMS = [(v, v+'鼓楼片区') for v in '仁义礼智信']
def current_year(): return timezone.localdate().year

class User(AbstractUser):
    role = models.CharField('角色', max_length=12, choices=[('super','超级管理员'),('admin','管理员')], default='admin')
    display_name = models.CharField('姓名', max_length=50)
    position = models.CharField('职务', max_length=80, blank=True)
    must_change_password = models.BooleanField('首次登录须改密', default=True)
    def __str__(self): return self.display_name or self.username

class ActiveManager(models.Manager):
    def get_queryset(self): return super().get_queryset().filter(deleted_at__isnull=True)

class Record(models.Model):
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)
    version = models.PositiveIntegerField('版本', default=1)
    deleted_at = models.DateTimeField('删除/作废时间', null=True, blank=True)
    deleted_reason = models.CharField('作废原因', max_length=300, blank=True)
    objects = ActiveManager()
    all_objects = models.Manager()
    class Meta:
        abstract = True
        ordering = ['-id']
    def delete(self, *args, **kwargs):
        raise ValidationError('关键记录禁止物理删除，请使用作废操作。')
    @property
    def person_status(self):
        return self.person.get_status_display() if hasattr(self,'person') else '—'
    @property
    def pending_note(self):
        module={'partyprofile':'party','welfarecase':'welfare','insurance':'insurance'}.get(self._meta.model_name)
        return '人员变动待核验' if module and PendingReview.objects.filter(person=self.person,module=module,resolved=False).exists() else '—'
    def __str__(self):
        for name in ['name','code','summary','description','content','label']:
            value=getattr(self,name,None)
            if isinstance(value,str) and value:return value[:70]
        if hasattr(self,'person_id'):return str(self.person)
        if hasattr(self,'profile_id'):return str(self.profile)
        if hasattr(self,'site_id'):return f'{self.site} · {self.date}'
        from .display import model_label
        return f'{model_label(self._meta.model_name)} #{self.pk}'

class Hamlet(Record):
    name = models.CharField('自然寨', max_length=60, unique=True)
    def __str__(self): return self.name

class VillagerGroup(Record):
    name = models.CharField('村民组', max_length=60, unique=True)
    hamlet = models.ForeignKey(Hamlet, verbose_name='自然寨', on_delete=PROTECT)
    def __str__(self): return self.name

class Branch(Record):
    name = models.CharField('党支部', max_length=80, unique=True)
    def __str__(self): return self.name

class Grid(Record):
    code = models.CharField('网格编号', max_length=6, unique=True)
    name = models.CharField('网格名称', max_length=80)
    branch = models.ForeignKey(Branch, verbose_name='网格党小组所属支部', on_delete=PROTECT, null=True, blank=True)
    def __str__(self): return f'{self.code} · {self.name}'

class Household(Record):
    code = models.CharField('户编号', max_length=40, unique=True)
    grid = models.ForeignKey(Grid, verbose_name='网格', on_delete=PROTECT)
    group = models.ForeignKey(VillagerGroup, verbose_name='村民组', on_delete=PROTECT)
    drum = models.CharField('鼓楼片区', max_length=2, choices=DRUMS)
    head = models.ForeignKey('Person', verbose_name='户主', on_delete=PROTECT, null=True, blank=True, related_name='headed_households')
    address = models.CharField('户籍地址', max_length=250)
    contact = models.CharField('联系电话', max_length=11, blank=True, validators=[phone])
    poverty = models.BooleanField('建档立卡户', default=False)
    allowance = models.BooleanField('低保户', default=False)
    special = models.BooleanField('特困供养户', default=False)
    disabled = models.BooleanField('残疾人户', default=False)
    veteran = models.BooleanField('退役军人户', default=False)
    def clean(self):
        if self.head_id and (self.head.household_id != self.pk or self.head.deleted_at or self.head.status != 'normal'):
            raise ValidationError('户主必须是本户内有效且正常的成员。')
    @property
    def population(self): return self.members.filter(status='normal', deleted_at__isnull=True).count()
    def __str__(self): return self.code

class Tag(Record):
    name = models.CharField('标签', max_length=60, unique=True)
    welfare = models.BooleanField('生成民政台账', default=False)
    interval = models.CharField('核验周期', max_length=12, choices=[('monthly','每月'),('quarterly','每季')], default='quarterly')
    def __str__(self): return self.name

class Person(Record):
    name = models.CharField('姓名', max_length=60)
    sex = models.CharField('性别', max_length=1, choices=[('M','男'),('F','女')])
    identity = models.CharField('身份证号', max_length=18, unique=True, validators=[identity])
    birth_date = models.DateField('出生日期')
    ethnicity = models.CharField('民族', max_length=30, choices=ETHNICITIES, default='侗族')
    household = models.ForeignKey(Household, verbose_name='所属户', on_delete=PROTECT, related_name='members')
    relation = models.CharField('与户主关系', max_length=30, choices=RELATIONS, default='其他')
    political = models.CharField('政治面貌', max_length=30, choices=POLITICAL, blank=True, default='群众')
    education = models.CharField('文化程度', max_length=30, choices=EDUCATION, blank=True)
    marital = models.CharField('婚姻状况', max_length=30, choices=MARITAL, blank=True)
    health = models.CharField('健康状况', max_length=30, default='健康', choices=[('健康','健康'),('一般','一般'),('残疾','残疾'),('其他','其他')])
    disability_type = models.CharField('残疾类别', max_length=40, choices=DISABILITY_TYPES, blank=True)
    disability_level = models.CharField('残疾等级', max_length=20, choices=DISABILITY_LEVELS, blank=True)
    data_review_notes = models.TextField('历史字段待核实说明', blank=True, editable=False)
    tags = models.ManyToManyField(Tag, verbose_name='民生标签', blank=True)
    phone = models.CharField('手机号', max_length=11, blank=True, validators=[phone])
    registered_address = models.CharField('个人户籍地址补充', max_length=250, blank=True)
    residence = models.CharField('实际居住地址', max_length=250, blank=True)
    bank_account = models.CharField('银行账号（业务需要时填写）', max_length=30, blank=True, validators=[bank_account])
    status = models.CharField('人员状态', max_length=16, choices=[('normal','正常'),('death','已注销 · 死亡'),('out','已注销 · 迁出'),('missing','失联')], default='normal')
    change_date = models.DateField('状态生效日期', default=date.today)
    change_reason = models.CharField('变动原因', max_length=250, blank=True)
    class Meta(Record.Meta):
        indexes = [models.Index(fields=['household','name'], name='person_house_name'), models.Index(fields=['status','birth_date'], name='person_status_birth')]
        constraints = [models.CheckConstraint(condition=Q(sex__in=['M','F']), name='person_valid_sex'),
                       models.CheckConstraint(condition=Q(status__in=['normal','death','out','missing']), name='person_valid_status')]
        constraints += [models.CheckConstraint(condition=Q(**{field+'__in': [v for v,_ in values]+([''] if blank else [])}), name='person_choice_'+field)
                        for field,values,blank in [('relation',RELATIONS,False),('political',POLITICAL,True),('education',EDUCATION,True),('marital',MARITAL,True),('disability_type',DISABILITY_TYPES,True),('disability_level',DISABILITY_LEVELS,True),('ethnicity',ETHNICITIES,False)]]
    def clean(self):
        if self.identity and len(self.identity)==18 and self.birth_date:
            if self.identity[6:14] != self.birth_date.strftime('%Y%m%d'):
                raise ValidationError({'birth_date':'出生日期与身份证不一致。'})
        if self.health=='残疾' and not (self.disability_type and self.disability_level):
            raise ValidationError('残疾人员须填写残疾类别和等级。')
        if self.disability_type and self.disability_level:self.data_review_notes=''
        if self.status in ['death','out'] and not self.change_reason:
            raise ValidationError({'change_reason':'注销须说明变动原因。'})
        if self.pk and self.status!='normal' and Household.objects.filter(head_id=self.pk).exists():
            raise ValidationError('请先为该户更换户主，再登记户主注销或失联。')
        if self.household_id:
            head_id=self.household.head_id
            if head_id == self.pk and self.relation != '户主':
                raise ValidationError({'relation':'当前人员是本户户主；更换户主请到家庭户档案操作。'})
            if self.relation == '户主' and head_id and head_id != self.pk:
                raise ValidationError({'relation':'本户已有户主；更换户主请到家庭户档案操作。'})
        if self.pk and Household.objects.filter(head_id=self.pk).exclude(pk=self.household_id).exists():
            raise ValidationError('请先在原户更换户主，再迁移该人员。')
    @property
    def age(self):
        d=timezone.localdate(); b=self.birth_date
        return d.year-b.year-((d.month,d.day)<(b.month,b.day))
    @property
    def display_tags(self):
        tags=list(self.tags.filter(deleted_at__isnull=True).values_list('name',flat=True))
        if self.age>=80:tags.append('80岁以上高龄老人（自动）')
        return '、'.join(tags) or '—'
    def __str__(self): return f'{self.name} · {self.household.code}'

class PopulationEvent(Record):
    person = models.ForeignKey(Person, verbose_name='村民', on_delete=PROTECT)
    kind = models.CharField('变动类型', max_length=20, choices=[('birth','出生'),('in','迁入'),('death','死亡'),('out','迁出'),('edit','档案变更'),('marriage','婚嫁换户')])
    date = models.DateField('生效日期', default=date.today)
    description = models.CharField('说明', max_length=300)

class PendingReview(Record):
    person = models.ForeignKey(Person, verbose_name='村民', on_delete=PROTECT)
    module = models.CharField('关联模块', max_length=20, choices=[('party','党员'),('welfare','民政'),('insurance','医保')])
    reason = models.CharField('待核验原因', max_length=300)
    resolved = models.BooleanField('已核验', default=False)
    conclusion = models.TextField('核验结论', blank=True)
    reviewer = models.ForeignKey(User, verbose_name='核验人', on_delete=PROTECT, null=True, blank=True)
    reviewed_at = models.DateTimeField('核验时间', null=True, blank=True)

class PartyProfile(Record):
    person = models.OneToOneField(Person, verbose_name='党员', on_delete=PROTECT)
    joined = models.DateField('入党日期', null=True, blank=True)
    confirmed = models.DateField('转正日期', null=True, blank=True)
    branch = models.ForeignKey(Branch, verbose_name='所属支部', on_delete=PROTECT, null=True, blank=True)
    title = models.CharField('党内职务', max_length=30, choices=[(x,x) for x in ['书记','副书记','委员','普通党员','其他']], default='普通党员')
    category = models.CharField('党员类别', max_length=12, choices=[('正式','正式'),('预备','预备')], default='正式')
    work_status = models.CharField('工作状态', max_length=20, choices=[('在村','在村'),('外出务工','外出务工'),('流动党员','流动党员')], default='在村')
    skills = models.CharField('特长和服务意向', max_length=250, blank=True)
    @property
    def party_age(self):
        if not self.joined:return '待补充'
        d=timezone.localdate(); return max(0,d.year-self.joined.year-((d.month,d.day)<(self.joined.month,self.joined.day)))
    @property
    def completeness(self):return '完整' if self.joined and self.branch_id else '待补充入党日期或支部'
    def clean(self):
        if self.confirmed and self.joined and self.confirmed<self.joined: raise ValidationError('转正日期不得早于入党日期。')
    def __str__(self): return str(self.person)

class PartyAssignment(Record):
    profile = models.ForeignKey(PartyProfile, verbose_name='党员', on_delete=PROTECT, related_name='assignments')
    grid = models.ForeignKey(Grid, verbose_name='服务网格', on_delete=PROTECT)
    role = models.CharField('网格身份', max_length=40, choices=[(x,x) for x in ['网格员','网格党小组组长','联户党员','其他']], default='联户党员')
    coverage = models.CharField('联户范围', max_length=250, blank=True)
    class Meta(Record.Meta):
        constraints=[models.UniqueConstraint(fields=['profile','grid'],condition=Q(deleted_at__isnull=True),name='one_active_party_grid')]

class Pledge(Record):
    profile = models.ForeignKey(PartyProfile, verbose_name='党员', on_delete=PROTECT)
    year = models.PositiveIntegerField('年度', default=current_year)
    content = models.TextField('承诺事项')
    date = models.DateField('承诺日期', default=date.today)
    status = models.CharField('完成状态', max_length=15, choices=[('进行中','进行中'),('已完成','已完成'),('已销号','已销号')], default='进行中')
    completed_date = models.DateField('完成日期', null=True, blank=True)
    def clean(self):
        if self.status!='进行中' and not self.completed_date: raise ValidationError('完成或销号时必须填写完成日期。')

class Asset(Record):
    code = models.CharField('资产编号', max_length=40, unique=True)
    name = models.CharField('资产名称', max_length=120)
    category = models.CharField('类别', max_length=30, choices=[(x,x) for x in ['房屋','设备设施','土地经营权','其他']])
    location = models.CharField('坐落位置', max_length=250)
    value = models.DecimalField('原值', max_digits=16, decimal_places=2, validators=[MinValueValidator(0)])
    status = models.CharField('状态', max_length=12, choices=[(x,x) for x in ['自用','出租','闲置','待处置']], default='自用')
    status_since = models.DateField('进入当前状态日期', default=date.today)
    responsible = models.CharField('责任人', max_length=60)
    notes = models.TextField('备注', blank=True)
    class Meta(Record.Meta):
        constraints=[models.CheckConstraint(condition=Q(value__gte=0),name='asset_nonnegative')]
    def __str__(self): return self.name

class Resource(Record):
    code = models.CharField('资源编号', max_length=40, unique=True)
    name = models.CharField('资源名称', max_length=120)
    category = models.CharField('类别', max_length=30, choices=[(x,x) for x in ['土地','林地','山场','水域','其他']])
    quantity = models.DecimalField('面积或数量', max_digits=14, decimal_places=2, validators=[MinValueValidator(0)])
    unit = models.CharField('单位', max_length=20, default='亩')
    ownership = models.CharField('权属', max_length=120)
    usage = models.CharField('使用方式', max_length=20, choices=[(x,x) for x in ['集体经营','发包','租赁','闲置']])
    tenant = models.CharField('承包人/承租人', max_length=100, blank=True)
    person = models.ForeignKey(Person, verbose_name='关联人员', on_delete=PROTECT, null=True, blank=True)
    household = models.ForeignKey(Household, verbose_name='关联户', on_delete=PROTECT, null=True, blank=True)
    def __str__(self): return self.name

class Contract(Record):
    code = models.CharField('合同编号', max_length=40, unique=True)
    asset = models.ForeignKey(Asset, verbose_name='关联资产', on_delete=PROTECT, null=True, blank=True)
    resource = models.ForeignKey(Resource, verbose_name='关联资源', on_delete=PROTECT, null=True, blank=True)
    tenant = models.CharField('承租方', max_length=100)
    starts = models.DateField('合同开始日期')
    ends = models.DateField('合同终止日期')
    annual_amount = models.DecimalField('年租金/收益', max_digits=16, decimal_places=2, validators=[MinValueValidator(0)])
    payment_method = models.CharField('支付方式', max_length=50, default='转账')
    next_due = models.DateField('下次应收日期')
    status = models.CharField('合同状态', max_length=15, choices=[('有效','有效'),('已终止','已终止')], default='有效')
    class Meta(Record.Meta):
        constraints=[models.CheckConstraint(condition=Q(ends__gte=models.F('starts')), name='contract_dates'),
                     models.CheckConstraint(condition=(Q(asset__isnull=False,resource__isnull=True)|Q(asset__isnull=True,resource__isnull=False)),name='contract_one_object')]
    def clean(self):
        if bool(self.asset_id)==bool(self.resource_id): raise ValidationError('合同必须且只能关联一项资产或资源。')
        if self.starts and self.ends and self.ends<self.starts: raise ValidationError('合同终止日期不能早于开始日期。')
    def __str__(self): return self.code

class RentDue(Record):
    contract = models.ForeignKey(Contract, verbose_name='合同', on_delete=PROTECT, related_name='dues')
    due_date = models.DateField('应收日期')
    amount = models.DecimalField('应收金额', max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    class Meta(Record.Meta):
        constraints=[models.UniqueConstraint(fields=['contract','due_date'],name='one_due_period'),models.CheckConstraint(condition=Q(amount__gt=0),name='due_positive')]
    @property
    def paid(self): return self.receipts.filter(deleted_at__isnull=True).aggregate(v=models.Sum('amount'))['v'] or Decimal(0)
    def __str__(self): return f'{self.contract} / {self.due_date}'

class Receipt(Record):
    due = models.ForeignKey(RentDue, verbose_name='应收期次', on_delete=PROTECT, related_name='receipts')
    date = models.DateField('收款日期', default=date.today)
    amount = models.DecimalField('收款金额', max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    notes = models.CharField('收款说明', max_length=250, blank=True)

class CashEntry(Record):
    date = models.DateField('日期', default=date.today)
    summary = models.CharField('摘要', max_length=250)
    direction = models.CharField('收支', max_length=8, choices=[('in','收入'),('out','支出')])
    amount = models.DecimalField('金额', max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    category = models.CharField('类别', max_length=30, choices=[(x,x) for x in ['经营收入','补助收入','工程支出','管理费用','其他']])
    contract = models.ForeignKey(Contract, verbose_name='关联合同', on_delete=PROTECT, null=True, blank=True)
    asset = models.ForeignKey(Asset, verbose_name='关联资产', on_delete=PROTECT, null=True, blank=True)
    handler = models.ForeignKey(User, verbose_name='经办人', on_delete=PROTECT)
    receipt = models.OneToOneField(Receipt, verbose_name='来源收款', on_delete=PROTECT, null=True, blank=True)
    class Meta(Record.Meta):
        constraints=[models.CheckConstraint(condition=Q(amount__gt=0),name='cash_positive'),models.CheckConstraint(condition=Q(direction__in=['in','out']),name='cash_direction')]

class Site(Record):
    kind = models.CharField('业务类型', max_length=10, choices=[('safety','安全生产'),('fire','消防巡查')])
    name = models.CharField('对象/点位名称', max_length=120)
    category = models.CharField('对象类型', max_length=50)
    address = models.CharField('位置描述', max_length=250)
    grid = models.ForeignKey(Grid, verbose_name='网格', on_delete=PROTECT)
    responsible = models.CharField('负责人', max_length=60, blank=True)
    phone = models.CharField('电话', max_length=11, blank=True, validators=[phone])
    core_area = models.BooleanField('位于景区核心区', default=False)
    person = models.ForeignKey(Person, verbose_name='关联村民', on_delete=PROTECT, null=True, blank=True)
    frequency = models.CharField('巡查周期', max_length=12, choices=[('weekly','每周'),('monthly','每月')], default='monthly')
    task_start = models.DateField('任务开始日期', default=date.today)
    def __str__(self): return self.name

class ChecklistItem(Record):
    kind = models.CharField('业务类型', max_length=10, choices=[('safety','安全生产'),('fire','消防巡查')])
    text = models.CharField('检查项', max_length=160)
    def __str__(self): return self.text

class Inspection(Record):
    site = models.ForeignKey(Site, verbose_name='检查对象/巡查点位', on_delete=PROTECT)
    date = models.DateField('巡查日期', default=date.today)
    inspectors = models.ManyToManyField(User, verbose_name='检查人员')
    result = models.CharField('检查结果', max_length=15, choices=[('normal','正常'),('hazard','发现隐患')], default='normal')
    description = models.TextField('异常/隐患说明', blank=True)
    checklist = models.JSONField('检查清单快照', default=list, blank=True)
    requirements = models.TextField('整改要求', blank=True)
    deadline = models.DateField('整改时限', null=True, blank=True)
    class Meta(Record.Meta): indexes=[models.Index(fields=['site','date'],name='inspection_site_date')]
    def clean(self):
        if self.result=='hazard' and not (self.description and self.deadline): raise ValidationError('发现隐患须填写说明和整改时限。')

class Hazard(Record):
    inspection = models.OneToOneField(Inspection, verbose_name='来源检查', on_delete=PROTECT)
    description = models.TextField('隐患描述')
    responsible = models.CharField('整改责任人', max_length=60, blank=True)
    deadline = models.DateField('整改时限')
    status = models.CharField('整改状态', max_length=15, choices=[('pending','待处理'),('progress','整改中'),('rectified','已整改待复查'),('closed','复查关闭')], default='pending')
    rectification = models.TextField('整改说明', blank=True)
    review_date = models.DateField('复查日期', null=True, blank=True)
    reviewer = models.ForeignKey(User, verbose_name='复查人', on_delete=PROTECT, null=True, blank=True)
    review_result = models.TextField('复查结果', blank=True)

class WelfareCase(Record):
    person = models.ForeignKey(Person, verbose_name='对象', on_delete=PROTECT)
    tag = models.ForeignKey(Tag, verbose_name='对象类别', on_delete=PROTECT)
    enrolled = models.DateField('纳入日期', default=date.today)
    supported_count = models.PositiveIntegerField('保障人数（按户）', default=1, validators=[MinValueValidator(1)])
    monthly_amount = models.DecimalField('月保障金额', max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    cause = models.CharField('致困原因', max_length=30, choices=[(x,x) for x in ['因病','因残','因学','缺劳动力','其他']], default='其他')
    measures = models.TextField('帮扶措施摘要', blank=True)
    status = models.CharField('对象状态', max_length=15, choices=[('active','在册'),('exit_suggested','退出建议'),('exited','已退出')], default='active')
    last_verified = models.DateField('最近核验日期', null=True, blank=True)
    class Meta(Record.Meta): constraints=[models.UniqueConstraint(fields=['person','tag'],name='one_welfare_category')]
    def __str__(self): return f'{self.person.name} · {self.tag.name}'

class WelfareVerification(Record):
    case = models.ForeignKey(WelfareCase, verbose_name='保障对象', on_delete=PROTECT)
    date = models.DateField('核验日期', default=date.today)
    population_change = models.TextField('家庭人口变化', blank=True)
    income_change = models.TextField('收入变化', blank=True)
    expense_change = models.TextField('刚性支出变化', blank=True)
    veto = models.BooleanField('存在一票否决情形', default=False)
    conclusion = models.CharField('建议结论', max_length=20, choices=[('continue','继续保障'),('adjust','调整'),('exit','退出建议')])
    notes = models.TextField('说明', blank=True)
    status = models.CharField('审核状态', max_length=12, choices=[('submitted','待审核'),('approved','已审核'),('rejected','已退回')], default='submitted')
    submitter = models.ForeignKey(User, verbose_name='提交人', on_delete=PROTECT, related_name='+')
    reviewer = models.ForeignKey(User, verbose_name='审核人', on_delete=PROTECT, null=True, blank=True, related_name='+')
    reviewed_at = models.DateTimeField('审核时间', null=True, blank=True)

class Insurance(Record):
    person = models.ForeignKey(Person, verbose_name='村民', on_delete=PROTECT)
    year = models.PositiveIntegerField('缴费年度', default=current_year)
    status = models.CharField('参保状态', max_length=16, choices=[('insured','已参保'),('uninsured','未参保'),('exempt','免缴'),('unknown','状态不明')], default='unknown')
    kind = models.CharField('参保类型', max_length=30, choices=[(x,x) for x in ['城乡居民医保','职工医保','其他']], default='城乡居民医保')
    payment_status = models.CharField('缴费状态', max_length=20, choices=[(x,x) for x in ['已缴','未缴','部分资助']], default='未缴')
    subsidy = models.CharField('资助类别', max_length=20, choices=[(x,x) for x in ['全额资助','定额资助','自行缴费']], default='自行缴费')
    amount = models.DecimalField('缴费金额', max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    paid_date = models.DateField('缴费日期', null=True, blank=True)
    source = models.CharField('数据来源', max_length=30, choices=[(x,x) for x in ['村干部登记','上级下发名单比对','村民自报']], default='村干部登记')
    reason = models.CharField('未参保/排查原因', max_length=250, blank=True)
    class Meta(Record.Meta):
        constraints=[models.UniqueConstraint(fields=['person','year'],name='one_insurance_year'),models.CheckConstraint(condition=Q(year__gte=2000,year__lte=2200),name='insurance_year_range')]

class Contact(Record):
    insurance = models.ForeignKey(Insurance, verbose_name='医保对象', on_delete=PROTECT)
    date = models.DateField('联系日期', default=date.today)
    method = models.CharField('联系情况', max_length=30, choices=[(x,x) for x in ['电话联系','上门走访','已做工作']])
    notes = models.TextField('过程记录')
    promised = models.DateField('承诺参保日期', null=True, blank=True)

class CertificateTemplate(Record):
    name = models.CharField('证明类型', max_length=80, unique=True)
    body = models.TextField('正文模板', help_text='支持 {name} {sex} {identity} {household} {grid} {address} {purpose} {recipient} {date}，不执行任何代码。')
    revision = models.PositiveIntegerField('模板版本', default=1)
    official = models.BooleanField('村方已核准措辞', default=False)
    def __str__(self): return self.name

class Certificate(Record):
    template = models.ForeignKey(CertificateTemplate, verbose_name='模板', on_delete=PROTECT)
    person = models.ForeignKey(Person, verbose_name='被证明人', on_delete=PROTECT)
    serial = models.CharField('证明编号', max_length=50, unique=True)
    purpose = models.CharField('证明用途', max_length=250)
    recipient = models.CharField('接收单位', max_length=160, blank=True)
    title_snapshot = models.CharField('证明标题快照', max_length=80)
    body_snapshot = models.TextField('开具内容快照')
    template_revision = models.PositiveIntegerField('开具模板版本')
    issuer = models.ForeignKey(User, verbose_name='开具人', on_delete=PROTECT)

class Task(Record):
    kind = models.CharField('任务类型', max_length=20, choices=[('fire','消防巡查'),('welfare','民生核验')])
    target_id = models.PositiveBigIntegerField('对象ID')
    label = models.CharField('任务名称', max_length=200)
    grid = models.ForeignKey(Grid, verbose_name='网格', on_delete=PROTECT)
    period = models.DateField('周期开始')
    deadline = models.DateField('截止日期')
    completed = models.BooleanField('已完成', default=False)
    class Meta(Record.Meta): constraints=[models.UniqueConstraint(fields=['kind','target_id','period'],name='task_unique_period')]

class Attachment(Record):
    model = models.CharField('业务表', max_length=60)
    object_id = models.PositiveBigIntegerField('记录编号')
    category = models.CharField('资料类别', max_length=80, default='业务附件')
    caption = models.CharField('说明', max_length=250, blank=True)
    original_name = models.CharField('文件名', max_length=250)
    file = models.FileField('文件', upload_to='attachments/%Y/%m/')
    mime = models.CharField('文件类型', max_length=100)
    uploader = models.ForeignKey(User, verbose_name='上传人', on_delete=PROTECT)
    class Meta(Record.Meta): indexes=[models.Index(fields=['model','object_id'],name='attachment_target'),models.Index(fields=['category','created_at'],name='attachment_category_date')]

class Audit(models.Model):
    at = models.DateTimeField('时间', auto_now_add=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name='操作人', on_delete=PROTECT, null=True)
    action = models.CharField('操作', max_length=50)
    model = models.CharField('业务表', max_length=60)
    object_id = models.PositiveBigIntegerField('记录编号', null=True)
    before = models.JSONField('原值', default=dict)
    after = models.JSONField('新值', default=dict)
    reason = models.TextField('说明', blank=True)
    class Meta: ordering=['-id']

class Submission(models.Model):
    key = models.UUIDField(primary_key=True)
    actor = models.ForeignKey(User, on_delete=PROTECT)
    scope = models.CharField(max_length=100)
    object_id = models.PositiveBigIntegerField()

class ImportBatch(Record):
    kind = models.CharField('导入类型', max_length=20)
    filename = models.CharField('文件名', max_length=250)
    year = models.PositiveIntegerField('比对年度', null=True, blank=True)
    results = models.JSONField('处理结果', default=list)
    creator = models.ForeignKey(User, verbose_name='处理人', on_delete=PROTECT)

class Project(Record):
    name = models.CharField('项目名称', max_length=120)
    category = models.CharField('类别', max_length=50)
    funds = models.DecimalField('资金', max_digits=16, decimal_places=2, validators=[MinValueValidator(0)])
    starts = models.DateField('开始日期')
    ends = models.DateField('结束日期')
    responsible = models.CharField('负责人', max_length=60)
    progress = models.PositiveIntegerField('进度百分比', default=0)
    people = models.ManyToManyField(Person, verbose_name='参与村民', blank=True)
    class Meta(Record.Meta): constraints=[models.CheckConstraint(condition=Q(progress__lte=100),name='project_progress')]
    def clean(self):
        if self.starts and self.ends and self.ends<self.starts:
            raise ValidationError({'ends':'项目结束日期不能早于开始日期。'})

class Business(Record):
    person = models.ForeignKey(Person, verbose_name='村民', on_delete=PROTECT)
    category = models.CharField('业务类别/自建栏目', max_length=80)
    date = models.DateField('办理日期', default=date.today)
    description = models.TextField('业务说明')
    handler = models.ForeignKey(User, verbose_name='经办人', on_delete=PROTECT)

class PartyActivity(Record):
    branch = models.ForeignKey(Branch, verbose_name='支部', on_delete=PROTECT)
    date = models.DateField('日期', default=date.today)
    name = models.CharField('组织生活名称', max_length=120)
    people = models.ManyToManyField(PartyProfile, verbose_name='参加党员', blank=True)
    notes = models.TextField('记录', blank=True)

class PartyDues(Record):
    profile = models.ForeignKey(PartyProfile, verbose_name='党员', on_delete=PROTECT)
    date = models.DateField('缴纳日期', default=date.today)
    amount = models.DecimalField('党费金额', max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    period = models.CharField('所属月份', max_length=7, help_text='例如 2026-12')

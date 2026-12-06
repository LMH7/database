import calendar
import json
import uuid
from datetime import date, timedelta
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.core.serializers.json import DjangoJSONEncoder
from . import models as m

class Conflict(ValidationError): pass

def snapshot(obj):
    d={}
    for f in obj._meta.concrete_fields:
        if f.name not in ['password','last_login']:
            v=getattr(obj,f.attname)
            if hasattr(v,'name') and not isinstance(v,str): v=v.name
            d[f.attname]=v
    for f in obj._meta.many_to_many:
        d[f.name]=list(getattr(obj,f.name).values_list('pk',flat=True)) if obj.pk else []
    return json.loads(json.dumps(d,cls=DjangoJSONEncoder))

def audit(actor,action,obj=None,before=None,reason='',after=None):
    return m.Audit.objects.create(actor=actor,action=action,model=obj._meta.model_name if obj else 'system',
        object_id=obj.pk if obj else None,before=before or {},after=after if after is not None else snapshot(obj) if obj else {},reason=reason)

def active_relations(obj):
    for f in obj._meta.fields:
        if isinstance(f,m.models.ForeignKey) and getattr(obj,f.attname):
            related=getattr(obj,f.name)
            if hasattr(related,'deleted_at') and related.deleted_at: raise ValidationError(f'{f.verbose_name}已作废，请重新选择。')

def validate_many_relations(obj):
    for field in obj._meta.many_to_many:
        related=field.related_model
        if hasattr(related,'all_objects') and getattr(obj,field.name).filter(deleted_at__isnull=False).exists():
            raise ValidationError(f'{field.verbose_name}包含已作废记录，请先处理关联。')

@transaction.atomic
def persist(form,actor,expected_version=None):
    obj=form.save(commit=False)
    before={}; old=None
    if obj.pk:
        old=obj.__class__.all_objects.select_for_update().get(pk=obj.pk)
        if expected_version is None or old.version != int(expected_version): raise Conflict('该记录已被其他干部修改，请刷新后重新核对。')
        if old.deleted_at: raise Conflict('该记录已作废，请先恢复。')
        before=snapshot(old);obj.version=old.version+1
    active_relations(obj)
    if isinstance(obj,m.CertificateTemplate) and old and old.body!=obj.body: obj.revision=old.revision+1
    if isinstance(obj,m.Asset) and old and old.status!=obj.status: obj.status_since=timezone.localdate()
    if isinstance(obj,m.Receipt):
        if old and old.due_id!=obj.due_id: raise ValidationError('收款所属应收期次不可修改，请作废后重新登记。')
        due=m.RentDue.objects.select_for_update().get(pk=obj.due_id)
        paid=due.paid-(old.amount if old else Decimal(0))
        if paid+obj.amount>due.amount: raise ValidationError('收款总额不得超过本期应收金额。')
    obj.full_clean(exclude=['head'] if isinstance(obj,m.Household) and not obj.head_id else [])
    obj.save();form.save_m2m()
    validate_many_relations(obj)
    audit(actor,'修改' if old else '新增',obj,before)
    if isinstance(obj,m.Person):
        sync_person(obj,old,actor,before)
        if not old:
            event=m.PopulationEvent.objects.create(person=obj,kind=form.cleaned_data.get('entry_kind') or 'in',date=obj.change_date,description='新增人员档案')
            audit(actor,'人员登记来源',event)
    elif isinstance(obj,m.PartyProfile):
        grids=form.cleaned_data.get('service_grids')
        if grids is not None:
            existing=set(obj.assignments.filter(deleted_at__isnull=True).values_list('grid_id',flat=True))
            selected=set(g.pk for g in grids)
            for grid in grids:
                if grid.pk not in existing:
                    assignment=m.PartyAssignment.objects.create(profile=obj,grid=grid)
                    audit(actor,'党员网格关联',assignment)
            for assignment in obj.assignments.filter(deleted_at__isnull=True).exclude(grid_id__in=selected):
                soft_delete(assignment,actor,'党员服务网格调整')
    elif isinstance(obj,m.Contract) and not old and obj.annual_amount>0:
        due=m.RentDue.objects.create(contract=obj,due_date=obj.next_due,amount=obj.annual_amount)
        audit(actor,'合同应收初始化',due)
    elif isinstance(obj,m.WelfareCase):
        if obj.status=='exited': obj.person.tags.remove(obj.tag)
        else: obj.person.tags.add(obj.tag)
        audit(actor,'同步保障身份标签',obj.person,reason='对象资格状态变化，保留历次核验')
    elif isinstance(obj,m.Receipt):
        entry=m.CashEntry.all_objects.filter(receipt=obj).first()
        eb=snapshot(entry) if entry else {}
        if not entry: entry=m.CashEntry(receipt=obj)
        entry.date=obj.date;entry.amount=obj.amount;entry.direction='in';entry.category='经营收入'
        entry.summary=f'合同{obj.due.contract.code}租金收款';entry.contract=obj.due.contract
        entry.asset=obj.due.contract.asset;entry.handler=actor;entry.version+=1
        entry.full_clean();entry.save();audit(actor,'收款同步流水',entry,eb)
    elif isinstance(obj,m.Inspection):
        if not old and obj.result=='hazard':
            hazard=m.Hazard.objects.create(inspection=obj,description=obj.description,deadline=obj.deadline)
            audit(actor,'检查发现隐患',hazard)
        if not old:
            tasks=m.Task.objects.filter(kind='fire',target_id=obj.site_id,period__lte=obj.date,deadline__gte=obj.date,completed=False)
            for task in tasks:
                b=snapshot(task);task.completed=True;task.version+=1;task.save();audit(actor,'巡查完成任务',task,b)
    return obj

def sync_person(obj,old,actor,before):
    for tag in obj.tags.filter(welfare=True,deleted_at__isnull=True):
        case,created=m.WelfareCase.all_objects.get_or_create(person=obj,tag=tag)
        if created: audit(actor,'档案标签建立保障台账',case)
    if old and any(before.get(k)!=snapshot(obj).get(k) for k in ['household_id','status','name','identity','birth_date','tags']):
        event=m.PopulationEvent.objects.create(person=obj,kind=obj.status if obj.status in ['death','out'] and old.status!=obj.status else 'edit',date=obj.change_date,description=obj.change_reason or '基础档案变更')
        audit(actor,'人口变动',event)
        modules=[]
        if m.PartyProfile.objects.filter(person=obj).exists(): modules.append('party')
        if m.WelfareCase.objects.filter(person=obj).exists(): modules.append('welfare')
        if m.Insurance.objects.filter(person=obj).exists(): modules.append('insurance')
        for module in modules:
            review=m.PendingReview.objects.filter(person=obj,module=module,resolved=False).first()
            reason=f'{timezone.localdate()} 档案变动：{obj.get_status_display()}，请人工核验业务状态'
            if review:
                b=snapshot(review);review.reason=reason;review.version+=1;review.save();audit(actor,'更新待核验',review,b)
            else:
                review=m.PendingReview.objects.create(person=obj,module=module,reason=reason);audit(actor,'生成待核验',review)

@transaction.atomic
def create_household(data,person_data,actor,key,fail=False):
    submission=m.Submission.objects.filter(key=key,actor=actor,scope='household').first()
    if submission: return m.Household.objects.get(pk=submission.object_id)
    grid=m.Grid.objects.select_for_update().get(pk=data['grid'].pk)
    # Lock the grid and allocate from all historical codes, including soft-deleted ones.
    prefix=f'ZX{grid.code}'
    codes=m.Household.all_objects.filter(code__startswith=prefix).values_list('code',flat=True)
    sequence=max([int(c[len(prefix):]) for c in codes if c[len(prefix):].isdigit()]+[0])+1
    household=m.Household(**data,code=f'{prefix}{sequence:06d}')
    household.full_clean(exclude=['head']);household.save()
    if fail: raise ValidationError('演示故障：家庭写入后、户主写入前回滚')
    person=m.Person(**person_data,household=household,relation='户主')
    person.full_clean();person.save()
    household.head=person;household.full_clean();household.save()
    audit(actor,'新增一户',household);audit(actor,'新增户主',person)
    m.Submission.objects.create(key=key,actor=actor,scope='household',object_id=household.pk)
    return household

@transaction.atomic
def soft_delete(obj,actor,reason):
    obj=obj.__class__.all_objects.select_for_update().get(pk=obj.pk)
    if obj.deleted_at: return obj
    if not reason.strip(): raise ValidationError('请填写作废原因。')
    if isinstance(obj,m.Person) and m.Household.objects.filter(head=obj).exists(): raise ValidationError('请先更换户主。')
    if isinstance(obj,m.Household):
        before=snapshot(obj);deleted_at=timezone.now()
        for person in obj.members.filter(deleted_at__isnull=True):
            pb=snapshot(person);person.deleted_at=deleted_at;person.deleted_reason='随家庭作废：'+reason;person.version+=1;person.save()
            audit(actor,'随家庭逻辑作废人员',person,pb,reason)
        obj.deleted_at=deleted_at;obj.deleted_reason=reason;obj.version+=1;obj.save()
        audit(actor,'作废',obj,before,reason)
        return obj
    if isinstance(obj,m.PartyAssignment) and obj.profile.assignments.filter(deleted_at__isnull=True).count()<=1: raise ValidationError('党员至少保留一个服务网格。')
    if isinstance(obj,m.RentDue) and obj.receipts.filter(deleted_at__isnull=True).exists(): raise ValidationError('该应收仍有收款，请先处理收款。')
    if isinstance(obj,m.CashEntry) and obj.receipt_id: raise ValidationError('请通过来源收款记录作废，自动同步流水。')
    if isinstance(obj,m.WelfareVerification) and obj.status=='approved':raise ValidationError('已审核核验不能直接作废，请新建一次核验记录修正。')
    if isinstance(obj,m.Task):raise ValidationError('周期任务不能直接作废，请维护对应点位或对象。')
    if isinstance(obj,m.Hazard) and obj.status!='closed':raise ValidationError('未关闭隐患请先通过整改流程处理，不可直接作废。')
    if isinstance(obj,m.PendingReview) and not obj.resolved:raise ValidationError('请完成人员变动核验，不直接作废待核验事项。')
    # No active child may point into a deleted parent. Historical rows remain intact.
    for rel in obj._meta.related_objects:
        if rel.one_to_many or rel.one_to_one:
            model=rel.related_model
            if model in [m.Audit,m.Submission,m.PendingReview,m.PopulationEvent]: continue
            if hasattr(model,'all_objects') and model.all_objects.filter(**{rel.field.name:obj},deleted_at__isnull=True).exists():
                if isinstance(obj,(m.Person,m.Receipt)): continue
                raise ValidationError('仍有关联业务记录，请先处理关联记录后再作废。')
    before=snapshot(obj);obj.deleted_at=timezone.now();obj.deleted_reason=reason;obj.version+=1;obj.save()
    audit(actor,'作废',obj,before,reason)
    if isinstance(obj,m.Inspection):
        for task in m.Task.objects.filter(kind='fire',target_id=obj.site_id,period__lte=obj.date,deadline__gte=obj.date):
            tb=snapshot(task);task.completed=m.Inspection.objects.filter(site_id=obj.site_id,date__gte=task.period,date__lte=task.deadline).exists();task.version+=1;task.save();audit(actor,'检查作废重算任务',task,tb)
    if isinstance(obj,m.Receipt):
        entry=m.CashEntry.objects.filter(receipt=obj).first()
        if entry:
            eb=snapshot(entry);entry.deleted_at=obj.deleted_at;entry.deleted_reason=reason;entry.version+=1;entry.save();audit(actor,'收款作废同步流水',entry,eb,reason)
    return obj

@transaction.atomic
def restore_version(model,pk,actor,audit_id=None):
    obj=model.all_objects.select_for_update().get(pk=pk);before=snapshot(obj);original_deleted_at=obj.deleted_at
    if isinstance(obj,(m.Receipt,m.CashEntry,m.Certificate,m.Inspection,m.Hazard,m.Task,m.WelfareVerification)) and audit_id:
        raise ValidationError('该记录涉及已生效业务，请使用对应业务流程修正，不直接回放历史。')
    if audit_id:
        log=m.Audit.objects.get(pk=audit_id,model=model._meta.model_name,object_id=pk)
        values=log.before
        if not values: raise ValidationError('该历史没有可恢复的前值。')
        for f in model._meta.concrete_fields:
            if f.name not in ['id','created_at','updated_at','version'] and f.attname in values:
                value=values[f.attname]
                setattr(obj,f.attname, f.to_python(value) if not isinstance(f,m.models.ForeignKey) else value)
    else:
        obj.deleted_at=None;obj.deleted_reason=''
        if isinstance(obj,m.Household):
            # Restore only members removed in this exact household operation.
            for person in m.Person.all_objects.select_for_update().filter(household=obj,deleted_at=original_deleted_at):
                pb=snapshot(person);person.deleted_at=None;person.deleted_reason='';person.version+=1;person.full_clean();person.save()
                audit(actor,'随家庭恢复人员',person,pb)
    active_relations(obj)
    if isinstance(obj,m.Receipt) and obj.due.paid+obj.amount>obj.due.amount: raise ValidationError('恢复收款将超过本期应收，请核对。')
    if isinstance(obj,m.Household) and not obj.head_id: raise ValidationError('恢复家庭前必须有有效户主。')
    obj.version+=1;obj.full_clean();obj.save()
    if audit_id:
        for field in model._meta.many_to_many:
            if field.name in values:
                getattr(obj,field.name).set(values[field.name])
        validate_many_relations(obj)
    if isinstance(obj,m.Person): sync_person(obj,None,actor,{})
    if isinstance(obj,m.Receipt):
        entry=m.CashEntry.all_objects.get(receipt=obj);eb=snapshot(entry);entry.deleted_at=None;entry.deleted_reason='';entry.version+=1;entry.save();audit(actor,'恢复收款同步流水',entry,eb)
    audit(actor,'恢复历史' if audit_id else '恢复作废',obj,before)
    return obj

@transaction.atomic
def transition_hazard(pk,actor,action,notes,responsible='',deadline=None):
    h=m.Hazard.objects.select_for_update().get(pk=pk);b=snapshot(h)
    if action=='assign' and h.status in ['pending','progress']:
        if not responsible: raise ValidationError('请指定责任人。')
        h.responsible=responsible;h.deadline=deadline or h.deadline;h.status='progress'
    elif action=='rectify' and h.status in ['pending','progress']:
        if not notes: raise ValidationError('请填写整改说明。')
        if not m.Attachment.objects.filter(model='hazard',object_id=h.pk,category='整改后照片').exists(): raise ValidationError('请先上传类别为“整改后照片”的图片佐证。')
        h.rectification=notes;h.status='rectified'
    elif action=='close' and h.status=='rectified':
        if not notes: raise ValidationError('请填写复查结果。')
        h.status='closed';h.reviewer=actor;h.review_date=timezone.localdate();h.review_result=notes
    elif action=='reopen' and h.status in ['rectified','closed']:
        if not notes: raise ValidationError('请填写退回原因。')
        h.status='progress';h.review_result=notes
    else: raise ValidationError('当前状态不允许该操作，请刷新页面。')
    h.version+=1;h.full_clean();h.save();audit(actor,'隐患'+action,h,b,notes);return h

@transaction.atomic
def approve_verification(pk,actor,approve=True):
    v=m.WelfareVerification.objects.select_for_update().get(pk=pk)
    if v.status!='submitted': raise ValidationError('本次核验已经处理，请勿重复审核。')
    case=m.WelfareCase.objects.select_for_update().get(pk=v.case_id);b=snapshot(v);cb=snapshot(case)
    # Default interpretation: "任一管理员" permits the submitter to review; audit identifies both.
    v.status='approved' if approve else 'rejected';v.reviewer=actor;v.reviewed_at=timezone.now();v.version+=1;v.save()
    if approve:
        case.last_verified=v.date;case.status='exit_suggested' if v.conclusion=='exit' else 'active';case.version+=1;case.save()
        for task in m.Task.objects.filter(kind='welfare',target_id=case.pk,period__lte=v.date,deadline__gte=v.date,completed=False):
            tb=snapshot(task);task.completed=True;task.version+=1;task.save();audit(actor,'核验完成任务',task,tb)
        audit(actor,'民政核验生效',case,cb,'退出仅为建议，不自动取消保障')
    audit(actor,'审核核验',v,b);return v

def period_bounds(d,frequency):
    if frequency=='weekly': start=d-timedelta(days=d.weekday());return start,start+timedelta(days=6)
    month=((d.month-1)//3)*3+1 if frequency=='quarterly' else d.month
    start=date(d.year,month,1);endmonth=month+2 if frequency=='quarterly' else month
    return start,date(d.year,endmonth,calendar.monthrange(d.year,endmonth)[1])

def generate_tasks(today=None):
    today=today or timezone.localdate();created=0
    targets=[('fire',s.pk,s.name,s.grid,s.task_start,s.frequency) for s in m.Site.objects.filter(kind='fire')]
    targets += [('welfare',c.pk,str(c),c.person.household.grid,c.enrolled,c.tag.interval) for c in m.WelfareCase.objects.filter(status='active',person__deleted_at__isnull=True)]
    for kind,pk,label,grid,start,frequency in targets:
        cursor=start
        # Bound an accidentally ancient date while retaining up to ten years of catch-up.
        if cursor < today-timedelta(days=3660): cursor=today-timedelta(days=3660)
        while cursor<=today:
            first,last=period_bounds(cursor,frequency)
            done=False
            if kind=='fire': done=m.Inspection.objects.filter(site_id=pk,date__gte=max(start,first),date__lte=last).exists()
            else: done=m.WelfareVerification.objects.filter(case_id=pk,status='approved',date__gte=max(start,first),date__lte=last).exists()
            _,yes=m.Task.all_objects.get_or_create(kind=kind,target_id=pk,period=first,defaults={'label':label,'grid':grid,'deadline':last,'completed':done})
            created+=int(yes);cursor=last+timedelta(days=1)
    return created

def reminders(today=None):
    today=today or timezone.localdate();items=[]
    for c in m.Contract.objects.filter(status='有效',ends__lte=today+timedelta(days=30)):
        items.append(('合同到期',f'{c.code} · {c.ends}',f'/records/contracts/{c.pk}/','danger' if c.ends<today else 'warning'))
    for due in m.RentDue.objects.select_related('contract').filter(due_date__lt=today,contract__deleted_at__isnull=True):
        remaining=due.amount-due.paid
        if remaining>0: items.append(('租金逾期',f'{due.contract} · 尚欠 ¥{remaining}',f'/records/rent-dues/{due.pk}/','danger' if (today-due.due_date).days>30 else 'warning'))
    six_months_ago=date(today.year-(today.month<=6), (today.month-7)%12+1, min(today.day,28))
    for a in m.Asset.objects.filter(status='闲置',status_since__lte=six_months_ago): items.append(('资产闲置',a.name,f'/records/assets/{a.pk}/','warning'))
    for h in m.Hazard.objects.exclude(status='closed').filter(deadline__lt=today): items.append(('隐患超期',h.description[:60],f'/records/hazards/{h.pk}/','danger'))
    return items

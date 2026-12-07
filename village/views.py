import json
from datetime import datetime
import uuid
from datetime import date
from pathlib import Path
from decimal import Decimal
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate,login,logout,update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError, ObjectDoesNotExist
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse, FileResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404,redirect,render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from . import models as m
from .registry import MODULES,READ_ONLY,MODEL_KEYS
from .forms import model_form,NewHouseholdForm,UploadForm,ImportForm,IssueForm,AccountForm,ChinesePasswordChangeForm,BackupConfigForm
from .services import (snapshot,audit,persist,create_household,soft_delete,restore_version,
    transition_hazard,approve_verification,generate_tasks,reminders,Conflict,visible_records)
from .importing import import_people,compare_insurance,workbook_bytes,HEADERS,people_template
from .display import history_changes,action_label,model_label
from .analytics import dashboard_data,age_cutoff
from .files import upload_attachment

def errors(exc):
    if isinstance(exc,ValidationError):return '；'.join(exc.messages)
    if isinstance(exc,ObjectDoesNotExist):return '记录不存在或已被删除，请刷新页面后核对。'
    return '数据冲突，请刷新后核对唯一编号和关联记录。'
def cfg(key):
    if key not in MODULES:raise Http404
    return MODULES[key]

def get_module_label(obj,field):
    if field=='population': return obj.population
    if field=='model':return model_label(obj.model)
    if field=='mime':return {'image/jpeg':'JPEG图片','image/png':'PNG图片','image/webp':'WebP图片','application/pdf':'PDF文档','video/mp4':'视频'}.get(obj.mime,'办公文档')
    display=getattr(obj,'get_'+field+'_display',None)
    value=display() if display else getattr(obj,field,'')
    if callable(value):value=value()
    if isinstance(value,bool):return '是' if value else '否'
    if value is None:return '—'
    if isinstance(value,datetime):return timezone.localtime(value).strftime('%Y-%m-%d %H:%M') if timezone.is_aware(value) else value.strftime('%Y-%m-%d %H:%M')
    if isinstance(value,date):return value.strftime('%Y-%m-%d')
    if isinstance(value,list):return '、'.join(str(x) for x in value)
    return str(value)

def field_title(model,name):
    aliases={'population':'有效家庭人口','age':'年龄','party_age':'党龄','paid':'已收金额','display_tags':'民生身份','completeness':'资料完整性','person_status':'人员状态','pending_note':'关联核验'}
    if name in aliases:return aliases[name]
    try:return str(model._meta.get_field(name).verbose_name)
    except Exception:return name

def login_view(request):
    if request.user.is_authenticated:return redirect('/')
    if request.method=='POST':
        from django.core.cache import cache
        key='login-'+request.META.get('REMOTE_ADDR','local');attempts=cache.get(key,0)
        if attempts>=10:messages.error(request,'尝试过于频繁，请10分钟后重试。')
        else:
            user=authenticate(request,username=request.POST.get('username'),password=request.POST.get('password'))
            if user:
                cache.delete(key);login(request,user);audit(user,'登录',reason='账号密码登录')
                target=request.GET.get('next','/')
                return redirect(target if url_has_allowed_host_and_scheme(target,{request.get_host()}) else '/')
            cache.set(key,attempts+1,600);messages.error(request,'账号或密码错误，或账号已停用。')
    return render(request,'login.html')

@require_POST
def logout_view(request):
    audit(request.user,'退出');logout(request);return redirect('/login/')

def password_view(request):
    form=ChinesePasswordChangeForm(request.user,request.POST or None)
    if request.method=='POST' and form.is_valid():
        user=form.save();user.must_change_password=False;user.save(update_fields=['must_change_password'])
        update_session_auth_hash(request,user);audit(user,'修改本人密码');messages.success(request,'密码已更新。');return redirect('/')
    return render(request,'form.html',{'form':form,'title':'首次登录请修改密码' if request.user.must_change_password else '修改本人密码','subtitle':'密码至少10位，请使用自己的办公密码。'})

def dashboard(request):
    from .backup import backup_status
    data=dashboard_data();data.update(title='村务工作台',reminders=reminders(),tasks=visible_records(m.Task).filter(completed=False).order_by('deadline')[:8],today=timezone.localdate(),backup=backup_status())
    return render(request,'dashboard.html',data)

def filtered(request,key):
    config=cfg(key);qs=config.model.all_objects.all() if request.GET.get('trash')=='1' else visible_records(config.model)
    if request.GET.get('trash')=='1':qs=qs.filter(deleted_at__isnull=False)
    query=request.GET.get('q','').strip()
    if query and config.search:
        q=Q()
        for field in config.search:q|=Q(**{field+'__icontains':query})
        qs=qs.filter(q)
    filters=[]
    for field in config.filters:
        related=config.model
        parts=field.split('__');f=None
        for name in parts:
            f=related._meta.get_field(name)
            if getattr(f,'related_model',None):related=f.related_model
        if isinstance(f,(m.models.ForeignKey,m.models.ManyToManyField)):
            options=[(str(o.pk),str(o)) for o in f.related_model.objects.all()]
        elif f.choices:options=[(str(v),label) for v,label in f.choices]
        elif isinstance(f,m.models.BooleanField):options=[('1','是'),('0','否')]
        else:options=[(str(v),str(v)) for v in config.model.objects.values_list(field,flat=True).distinct() if v is not None]
        selected=request.GET.get(field,'')
        if selected:
            try:
                v=selected=='1' if isinstance(f,m.models.BooleanField) else selected
                qs=qs.filter(**{field:v})
            except (ValueError,ValidationError):qs=qs.none()
        filters.append({'key':field,'label':str(f.verbose_name),'options':options,'value':selected})
    start=request.GET.get('start');end=request.GET.get('end')
    datefield='date' if any(f.name=='date' for f in config.model._meta.fields) else 'created_at__date'
    for v,op in [(start,'gte'),(end,'lte')]:
        if v:
            try:date.fromisoformat(v);qs=qs.filter(**{datefield+'__'+op:v})
            except ValueError:pass
    if key=='people' and request.GET.get('elderly')=='1':qs=qs.filter(birth_date__lte=age_cutoff(timezone.localdate(),80))
    return qs.distinct(),filters

def record_list(request,key):
    config=cfg(key);qs,filters=filtered(request,key);page=Paginator(qs,25).get_page(request.GET.get('page'))
    rows=[{'obj':o,'values':[get_module_label(o,f) for f in config.columns]} for o in page]
    params=request.GET.copy();params.pop('page',None)
    return render(request,'list.html',{'title':config.title,'module':key,'config':config,'rows':rows,'headers':[field_title(config.model,f) for f in config.columns],
        'page':page,'filters':filters,'params':params.urlencode(),'can_create':key not in READ_ONLY,'trash':request.GET.get('trash')=='1'})

def editable(key,obj=None):
    if key in READ_ONLY:return False
    if obj and isinstance(obj,(m.Inspection,m.Receipt,m.WelfareVerification)):return False
    if obj and isinstance(obj,m.CashEntry) and obj.receipt_id:return False
    return True

def record_form(request,key,pk=None):
    config=cfg(key);obj=get_object_or_404(config.model.objects,pk=pk) if pk else None
    if not editable(key,obj):return HttpResponseForbidden('请使用该记录的业务操作流程。')
    if key=='households' and not obj:return redirect('/households/new/')
    # A successful repeated POST returns its original result before uniqueness validation.
    if request.method=='POST':
        try:
            submitted=uuid.UUID(request.POST.get('token',''))
            previous=m.Submission.objects.filter(key=submitted,actor=request.user,scope=f'{key}:{pk or "new"}').first()
            if previous:return redirect('detail',key=key,pk=previous.object_id)
        except ValueError:pass
    initial={k:v for k,v in request.GET.items() if k in ['household','site','profile','case','due','insurance']} if not obj and request.method=='GET' else None
    form=model_form(key,request.POST or None,instance=obj,initial=initial)
    if request.method=='POST' and form.is_valid():
        try:
            token=uuid.UUID(request.POST.get('token',''))
            with transaction.atomic():
                scope=f'{key}:{pk or "new"}'
                existing=m.Submission.objects.filter(key=token,actor=request.user,scope=scope).first()
                if existing:return redirect('detail',key=key,pk=existing.object_id)
                if key=='verifications':form.instance.submitter=request.user
                if key=='inspections':
                    form.instance.checklist=[{'item':field.label.replace('检查项 · ',''),'result':form.cleaned_data[name]} for name,field in form.fields.items() if name.startswith('check_')]
                    if any(x['result']=='no' for x in form.instance.checklist) and form.cleaned_data['result']=='normal':raise ValidationError('检查项存在异常，请将检查结果改为发现隐患。')
                if key=='cash' and obj and obj.receipt_id:raise ValidationError('自动流水通过收款流程维护。')
                saved=persist(form,request.user,request.POST.get('version') if obj else None)
                m.Submission.objects.create(key=token,actor=request.user,scope=scope,object_id=saved.pk)
            messages.success(request,'已保存，相关统计同步更新。');return redirect('detail',key=key,pk=saved.pk)
        except (ValidationError,IntegrityError,ValueError) as e:form.add_error(None,errors(e))
    return render(request,'form.html',{'form':form,'title':('修改' if obj else '新增')+config.title,'module':key,'version':obj.version if obj else '',
        'token':request.POST.get('token') or uuid.uuid4(),'subtitle':'人员、家庭和业务共用基础档案；删除使用作废保留历史。'})

def new_household(request):
    if request.method=='POST':
        try:
            previous=m.Submission.objects.filter(key=uuid.UUID(request.POST.get('token','')),actor=request.user,scope='household').first()
            if previous:return redirect('detail',key='households',pk=previous.object_id)
        except ValueError:pass
    form=NewHouseholdForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        try:
            d=form.cleaned_data
            obj=create_household({k:d[k] for k in ['grid','group','drum','address','contact']},{k:d[k] for k in ['name','sex','identity','birth_date','political']},request.user,uuid.UUID(request.POST.get('token','')))
            messages.success(request,'家庭与户主已在同一事务中登记。');return redirect('detail',key='households',pk=obj.pk)
        except (ValidationError,IntegrityError,ValueError) as e:form.add_error(None,errors(e))
    return render(request,'form.html',{'form':form,'title':'新增一户村民','token':request.POST.get('token') or uuid.uuid4(),'subtitle':'一次登记家庭和户主，生成唯一户编号；其他成员可在户档案中继续添加。'})

def related_sections(obj):
    sections=[]
    def add(title,key,qs):
        objects=list(qs[:30]);sections.append({'title':title,'key':key,'rows':objects})
    if isinstance(obj,m.Household):add('家庭成员','people',m.Person.objects.filter(household=obj))
    if isinstance(obj,m.Person):
        add('党员档案','party',m.PartyProfile.objects.filter(person=obj))
        add('同户成员','people',m.Person.objects.filter(household=obj.household))
        add('保障台账','welfare',m.WelfareCase.objects.filter(person=obj))
        add('医保年度记录','insurance',m.Insurance.objects.filter(person=obj))
        add('关联项目','projects',m.Project.objects.filter(people=obj))
        add('日常业务','business',m.Business.objects.filter(person=obj))
        add('证明记录','certificates',m.Certificate.objects.filter(person=obj))
        add('人口变动','events',m.PopulationEvent.objects.filter(person=obj))
        add('人员变动待核验','reviews',m.PendingReview.objects.filter(person=obj,resolved=False))
    if isinstance(obj,m.PartyProfile):
        add('服务网格','assignments',m.PartyAssignment.objects.filter(profile=obj));add('承诺践诺','pledges',m.Pledge.objects.filter(profile=obj))
    if isinstance(obj,m.Contract):add('应收期次','rent-dues',m.RentDue.objects.filter(contract=obj))
    if isinstance(obj,m.RentDue):add('收款记录','receipts',m.Receipt.objects.filter(due=obj))
    if isinstance(obj,m.Site):add('历史巡查','inspections',m.Inspection.objects.filter(site=obj))
    if isinstance(obj,m.Inspection):add('整改隐患','hazards',m.Hazard.objects.filter(inspection=obj))
    if isinstance(obj,m.WelfareCase):add('核验记录','verifications',m.WelfareVerification.objects.filter(case=obj))
    if isinstance(obj,m.Insurance):add('征缴联系','contacts',m.Contact.objects.filter(insurance=obj))
    return sections

def detail(request,key,pk):
    config=cfg(key);obj=get_object_or_404(config.model.all_objects,pk=pk)
    fields=[]
    for f in obj._meta.concrete_fields:
        if f.name in ['id','version','deleted_at','deleted_reason','checklist']:continue
        fields.append((f.verbose_name,get_module_label(obj,f.name)))
    for f in obj._meta.many_to_many:fields.append((f.verbose_name,'、'.join(str(x) for x in getattr(obj,f.name).all()) or '—'))
    if isinstance(obj,m.Person):fields.append(('自动计算年龄',obj.age))
    if isinstance(obj,m.Person):fields.append(('综合民生身份',obj.display_tags))
    history=m.Audit.objects.filter(model=config.model._meta.model_name,object_id=pk).select_related('actor')[:50]
    previews=[]
    for log in history:
        log.action=action_label(log.action)
        previews.append({'log':log,'changes':history_changes(config.model,log)})
    return render(request,'detail.html',{'title':config.title,'module':key,'obj':obj,'fields':fields,'related':related_sections(obj),
        'history':previews,'attachments':m.Attachment.objects.filter(model=obj._meta.model_name,object_id=obj.pk),
        'upload_form':UploadForm(),'can_edit':editable(key,obj),'can_restore_history':key not in ['receipts','cash','certificates','inspections','hazards','tasks','verifications'],
        'is_hazard':isinstance(obj,m.Hazard),'is_review':isinstance(obj,m.PendingReview),'is_verification':isinstance(obj,m.WelfareVerification),
        'users':m.User.objects.filter(is_active=True),'checklist':[
            {'item':v['item'],'result':{'yes':'正常','no':'异常','na':'不适用'}.get(v['result'],v['result'])} for v in obj.checklist
        ] if isinstance(obj,m.Inspection) else None})

def delete_record(request,key,pk):
    config=cfg(key);obj=get_object_or_404(config.model.all_objects,pk=pk)
    return render(request,'delete.html',{'title':'删除 / 作废'+config.title,'module':key,'obj':obj,'config':config})

@require_POST
def mutate(request,key,pk,action):
    config=cfg(key);obj=get_object_or_404(config.model.all_objects,pk=pk)
    try:
        if action=='delete':soft_delete(obj,request.user,request.POST.get('reason',''))
        elif action=='restore':restore_version(config.model,pk,request.user)
        elif action=='version':restore_version(config.model,pk,request.user,int(request.POST['audit_id']))
        else:raise Http404
        messages.success(request,'操作完成，历史记录已保留。')
    except (ValidationError,IntegrityError,ValueError,KeyError,ObjectDoesNotExist) as e:messages.error(request,errors(e))
    return redirect('detail',key=key,pk=pk)

@require_POST
def hazard_action(request,pk):
    try:
        deadline=date.fromisoformat(request.POST['deadline']) if request.POST.get('deadline') else None
        transition_hazard(pk,request.user,request.POST.get('action'),request.POST.get('notes',''),request.POST.get('responsible',''),deadline)
        messages.success(request,'隐患处理已记录。')
    except (ValidationError,ValueError,ObjectDoesNotExist) as e:messages.error(request,errors(e))
    return redirect('detail',key='hazards',pk=pk)

@require_POST
def verification_action(request,pk):
    try:approve_verification(pk,request.user,request.POST.get('action')=='approve');messages.success(request,'核验审核已保存。')
    except (ValidationError,ObjectDoesNotExist) as e:messages.error(request,errors(e))
    return redirect('detail',key='verifications',pk=pk)

@require_POST
def resolve_review(request,pk):
    obj=get_object_or_404(m.PendingReview.objects,pk=pk)
    if not request.POST.get('conclusion','').strip():messages.error(request,'请填写人工核验结论。')
    else:
        with transaction.atomic():
            obj=m.PendingReview.objects.select_for_update().get(pk=pk)
            if not obj.resolved:
                b=snapshot(obj);obj.resolved=True;obj.conclusion=request.POST['conclusion'];obj.reviewer=request.user;obj.reviewed_at=timezone.now();obj.version+=1;obj.save();audit(request.user,'完成人员变动核验',obj,b)
        messages.success(request,'已记录核验结论。业务状态请在对应台账中维护。')
    return redirect('detail',key='reviews',pk=pk)

def export(request,key):
    config=cfg(key);qs,_=filtered(request,key)
    if qs.count()>50000:return HttpResponse('请筛选后分批导出，每批最多50000条。',status=400)
    columns=[f for f in config.model._meta.concrete_fields if not isinstance(f,m.models.FileField)]+list(config.model._meta.many_to_many)
    def value(obj,f):
        if f.many_to_many:return '、'.join(str(x) for x in getattr(obj,f.name).all())
        return get_module_label(obj,f.name)
    selected=request.GET.getlist('columns')
    if selected:columns=[f for f in columns if f.name in selected]
    extra=[]
    if config.model!=m.Person and hasattr(config.model,'person'):
        extra=['姓名','身份证号','手机号','户编号','网格','银行账号']
    rows=[]
    for obj in qs:
        row=[value(obj,f) for f in columns]
        if extra:
            p=obj.person
            if p:row.extend([p.name,p.identity,p.phone,p.household.code,str(p.household.grid),p.bank_account])
            else:row.extend(['']*len(extra))
        rows.append(row)
    data=workbook_bytes([str(f.verbose_name) for f in columns]+extra,rows)
    audit(request.user,'导出全部字段',reason=f'{key} {qs.count()}条；包含完整授权字段')
    response=HttpResponse(data,content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');response['Content-Disposition']=f'attachment; filename="{key}.xlsx"';return response

def import_view(request):
    form=ImportForm(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        try:
            d=form.cleaned_data;batch=import_people(d['file'],request.user) if d['kind']=='people' else compare_insurance(d['file'],d['year'],request.user)
            return redirect('import_result',pk=batch.pk)
        except ValidationError as e:form.add_error(None,errors(e))
    return render(request,'import.html',{'title':'Excel 导入与医保比对','form':form,'batches':m.ImportBatch.objects.all()[:12]})

def import_template(request,kind):
    if kind not in ['people','insurance']:raise Http404
    headers=HEADERS if kind=='people' else ['身份证号','姓名']
    data=people_template() if kind=='people' else workbook_bytes(headers,[])
    response=HttpResponse(data,content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');response['Content-Disposition']=f'attachment; filename="{kind}-template.xlsx"';return response

def import_result(request,pk):
    batch=get_object_or_404(m.ImportBatch.objects,pk=pk);headers=list(dict.fromkeys(k for row in batch.results for k in row))
    if request.GET.get('download'):
        audit(request.user,'导出导入核对表',batch)
        response=HttpResponse(workbook_bytes(headers,[[r.get(k,'') for k in headers] for r in batch.results]),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');response['Content-Disposition']='attachment; filename="import-results.xlsx"';return response
    page=Paginator(batch.results,50).get_page(request.GET.get('page'))
    from collections import Counter
    return render(request,'import_result.html',{'title':'处理结果 · '+batch.filename,'batch':batch,'headers':headers,'rows':[[r.get(k,'') for k in headers] for r in page], 'summary':dict(Counter(r.get('结果') for r in batch.results)),'page':page,'params':''})

@require_POST
def attachment_upload(request,key,pk):
    obj=get_object_or_404(cfg(key).model.objects,pk=pk);form=UploadForm(request.POST,request.FILES)
    if form.is_valid():
        try:upload_attachment(form,obj,request.user);messages.success(request,'附件已归档。')
        except ValidationError as e:messages.error(request,errors(e))
    else:messages.error(request,'请选择文件并填写资料类别。')
    return redirect('detail',key=key,pk=pk)

def attachment_download(request,pk):
    att=get_object_or_404(m.Attachment.objects,pk=pk)
    # Authentication is enforced by middleware for downloads, too.
    if not Path(att.file.path).is_file():raise Http404('文件缺失，请核对备份')
    audit(request.user,'查看/下载附件',att)
    response=FileResponse(att.file.open('rb'),as_attachment=request.GET.get('download')=='1',filename=att.original_name,content_type=att.mime)
    if request.GET.get('download')!='1' and att.mime=='application/pdf':
        response['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'self'; frame-ancestors 'none'"
    response['X-Content-Type-Options']='nosniff';return response

def issue(request):
    initial={'person':request.GET.get('person')} if request.GET.get('person') else {}
    form=IssueForm(request.POST or None,initial=initial);preview=None
    if request.method=='POST' and form.is_valid():
        d=form.cleaned_data;p=d['person'];template=d['template'];today=timezone.localdate()
        variables={'name':p.name,'sex':p.get_sex_display(),'identity':p.identity,'household':p.household.code,'grid':str(p.household.grid),
            'address':p.registered_address or p.household.address,'purpose':d['purpose'],'recipient':d['recipient'],'date':str(today)}
        try:
            import string
            body=[]
            for literal,field,spec,conv in string.Formatter().parse(template.body):
                body.append(literal)
                if field is not None:
                    if field not in variables or spec or conv:raise ValidationError('模板含不支持的变量，请先修改模板。')
                    body.append(variables[field])
            preview=''.join(body)
            if request.POST.get('action')=='confirm':
                with transaction.atomic():
                    token=uuid.UUID(request.POST.get('token',''));existing=m.Submission.objects.filter(key=token,actor=request.user,scope='certificate').first()
                    if existing:return redirect('print_certificate',pk=existing.object_id)
                    cert=m.Certificate.objects.create(template=template,person=p,serial=f'ZX-{today:%Y%m%d}-{uuid.uuid4().hex[:10].upper()}',purpose=d['purpose'],recipient=d['recipient'],title_snapshot=template.name,body_snapshot=preview,template_revision=template.revision,issuer=request.user)
                    m.Submission.objects.create(key=token,actor=request.user,scope='certificate',object_id=cert.pk);audit(request.user,'开具证明',cert)
                return redirect('print_certificate',pk=cert.pk)
        except (ValidationError,ValueError,IntegrityError) as e:form.add_error(None,errors(e))
    return render(request,'issue.html',{'title':'开具证明','form':form,'preview':preview,'token':request.POST.get('token') or uuid.uuid4()})

def print_certificate(request,pk):
    cert=get_object_or_404(m.Certificate.all_objects,pk=pk);audit(request.user,'证明预览/重打',cert)
    return render(request,'print.html',{'cert':cert})

def asset_label(request,pk):
    obj=get_object_or_404(m.Asset.objects,pk=pk);audit(request.user,'打印资产标签',obj)
    return render(request,'asset_label.html',{'obj':obj})

def organization(request):
    branches=[]
    for b in m.Branch.objects.all():
        grids=[]
        for g in m.Grid.objects.filter(branch=b):grids.append({'grid':g,'assignments':visible_records(m.PartyAssignment).filter(grid=g).select_related('profile__person')})
        branches.append({'branch':b,'grids':grids,'members':visible_records(m.PartyProfile).filter(branch=b).count()})
    return render(request,'organization.html',{'title':'党组织与网格联户','branches':branches,'pending_party':visible_records(m.PartyProfile).filter(branch__isnull=True)})

def accounts(request):
    if request.user.role!='super':return HttpResponseForbidden('只有超级管理员可开通和维护账号。')
    action=request.POST.get('action','create') if request.method=='POST' else None
    form=AccountForm(request.POST if action=='create' else None)
    if request.method=='POST':
        try:
            if action=='create' and form.is_valid():
                d=form.cleaned_data;validate_password(d['password']);u=m.User.objects.create_user(**d,role='admin',must_change_password=True);audit(request.user,'开通管理员',u);messages.success(request,'管理员已开通，首次登录须改密。');return redirect('/accounts/')
            elif action in ['reset','disable','enable']:
                u=get_object_or_404(m.User,pk=request.POST.get('user_id'),role='admin');before=snapshot(u)
                if action=='reset':
                    password=request.POST.get('new_password','');validate_password(password,u);u.set_password(password);u.must_change_password=True
                else:u.is_active=action=='enable'
                u.save();audit(request.user,{'reset':'重置账号密码','disable':'停用账号','enable':'启用账号'}[action],u,before);messages.success(request,'账号维护已记录。');return redirect('/accounts/')
        except (ValidationError,IntegrityError) as e:messages.error(request,errors(e))
    return render(request,'accounts.html',{'title':'账号开通与维护','form':form,'users':m.User.objects.all()})

def audit_list(request):
    qs=m.Audit.objects.select_related('actor').all();q=request.GET.get('q','')
    if q:
        from .display import MODEL_LABELS
        matches=[name for name,label in MODEL_LABELS.items() if q in label]
        qs=qs.filter(Q(action__icontains=q)|Q(model__icontains=q)|Q(model__in=matches)|Q(actor__display_name__icontains=q)|Q(reason__icontains=q))
    page=Paginator(qs,30).get_page(request.GET.get('page'))
    for log in page:log.model=model_label(log.model);log.action=action_label(log.action)
    params=request.GET.copy();params.pop('page',None)
    return render(request,'audit.html',{'title':'操作日志','page':page,'params':params.urlencode()})

@require_POST
def refresh_tasks(request):
    count=generate_tasks();audit(request.user,'补齐周期任务',reason=f'新增{count}项');messages.success(request,f'已检查周期任务，新增{count}项。');return redirect('/records/tasks/')

def statistics(request):return render(request,'statistics.html',{'title':'村情与业务统计',**dashboard_data()})

def backup_center(request):
    from .backup import backup_status,backup_files,configure_backup,create_backup,replicate_backup,verify_backup
    status=backup_status();form=BackupConfigForm(initial={'mirror_path':status['mirror_path']})
    if request.method=='POST':
        try:
            action=request.POST.get('action')
            if action=='configure':
                form=BackupConfigForm(request.POST)
                if form.is_valid():
                    configure_backup(form.cleaned_data['mirror_path'],request.user);messages.success(request,'副本目录已保存，请立即备份或复制最近备份，确认连接正常。');return redirect('/backups/')
            elif action=='create':
                path=create_backup(request.user);verify_backup(path)
                status=backup_status();messages.success(request,'本地数据库与附件备份已生成，并通过内容校验。')
                if not status['mirror_ok']:messages.warning(request,'本地备份有效，但独立设备副本尚未成功：'+status['mirror'].get('error','请检查配置。'))
                return redirect('/backups/')
            elif action=='replicate':
                files=backup_files()
                if not files:raise ValidationError('请先生成一份本地备份。')
                result=replicate_backup(files[0],request.user)
                if not result['ok']:raise ValidationError(result['error'])
                messages.success(request,'最近备份已复制到副本目录，整包哈希与内部文件均校验通过。');return redirect('/backups/')
            elif action=='verify':
                files=backup_files()
                if not files:raise ValidationError('尚无可校验的备份。')
                manifest=verify_backup(files[0]);audit(request.user,'人工校验备份',reason=files[0].name)
                messages.success(request,f'备份包校验通过，共{len(manifest["files"])}个数据库及附件文件。');return redirect('/backups/')
            else:raise ValidationError('请选择有效的备份操作。')
        except (ValidationError,OSError) as exc:
            messages.error(request,errors(exc) if isinstance(exc,ValidationError) else '目录不可写或备份文件无法访问，请检查磁盘和服务账号权限。')
    files=[{'name':p.name,'size_mb':round(p.stat().st_size/1024/1024,2),'at':datetime.fromtimestamp(p.stat().st_mtime)} for p in backup_files()[:30]]
    return render(request,'backups.html',{'title':'数据备份与恢复','backup':backup_status(),'files':files,'form':form})

def backup_download(request,name):
    from django.conf import settings
    import re
    if not re.fullmatch(r'village-[0-9-]+\.zip',name):raise Http404
    path=settings.BACKUP_ROOT/name
    if not path.is_file():raise Http404
    audit(request.user,'下载完整备份',reason=name)
    return FileResponse(path.open('rb'),as_attachment=True,filename=name,content_type='application/zip')

def health(request):return JsonResponse({'status':'ok'})

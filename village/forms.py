from datetime import date
from django import forms
from django.core.exceptions import ValidationError
from . import models as m
from .registry import MODULES
from .choices import SAFETY_TYPES, FIRE_TYPES
from django.contrib.auth.forms import PasswordChangeForm
import unicodedata

class ChinesePasswordChangeForm(PasswordChangeForm):
    error_messages={**PasswordChangeForm.error_messages,
        'password_incorrect':'原密码不正确，请重新输入。',
        'password_mismatch':'两次输入的新密码不一致，请重新输入。'}
    old_password=forms.CharField(label='原密码',widget=forms.PasswordInput(attrs={'autocomplete':'current-password'}),error_messages={'required':'请输入原密码。'})
    new_password1=forms.CharField(label='新密码',widget=forms.PasswordInput(attrs={'autocomplete':'new-password'}),help_text='至少10位，请避免常见或纯数字密码。',error_messages={'required':'请输入新密码。'})
    new_password2=forms.CharField(label='再次输入新密码',widget=forms.PasswordInput(attrs={'autocomplete':'new-password'}),error_messages={'required':'请再次输入新密码。'})

class DateInput(forms.DateInput):
    input_type='date'

class CsvMultipleChoice(forms.MultipleChoiceField):
    def clean(self,value):return ','.join(super().clean(value))

def model_form(module, data=None, instance=None, **kwargs):
    config=MODULES[module];extra={}
    if config.model==m.PartyProfile:
        extra['service_grids']=forms.ModelMultipleChoiceField(label='服务网格（至少一个）',queryset=m.Grid.objects.all())
        extra['skills']=CsvMultipleChoice(label='特长或服务意向',choices=[(x,x) for x in ['政策宣传','矛盾调解','旅游服务','消防安全','非遗传承','其他']],required=False)
    if config.model==m.Person:
        extra['entry_kind']=forms.ChoiceField(label='新登记来源',choices=[('in','迁入/补登'),('birth','出生')],required=False,initial='in')
        def clean_identity(self):
            value=self.cleaned_data['identity'].strip().upper()
            existing=m.Person.all_objects.filter(identity=value).exclude(pk=self.instance.pk).select_related('household').first()
            if existing:raise ValidationError(f'该身份证号已登记在户[{existing.household.code}]中，请核实原档案。')
            return value
        extra['clean_identity']=clean_identity
        # Normalize BEFORE field validators, including lowercase x in ID numbers.
        if data is not None:
            data=data.copy();data['identity']=unicodedata.normalize('NFKC',str(data.get('identity',''))).strip().upper()
    widgets={f.name:DateInput(format='%Y-%m-%d') for f in config.model._meta.fields if isinstance(f,m.models.DateField) and not isinstance(f,m.models.DateTimeField)}
    widgets.update({f.name:forms.Textarea(attrs={'rows':3}) for f in config.model._meta.fields if isinstance(f,m.models.TextField)})
    Base=forms.modelform_factory(config.model,fields=config.fields,widgets=widgets)
    Form=type('BusinessForm',(Base,),extra)
    form=Form(data=data,instance=instance,**kwargs)
    for name,field in form.fields.items():
        if isinstance(field,forms.ModelChoiceField):
            field.empty_label='请选择'
            model=field.queryset.model
            if hasattr(model,'deleted_at'): field.queryset=field.queryset.filter(deleted_at__isnull=True)
        elif isinstance(field,forms.ChoiceField) and not isinstance(field,forms.MultipleChoiceField):
            field.choices=[(value,'请选择' if value=='' else label) for value,label in field.choices]
    if config.model==m.Household and instance:
        form.fields['head'].queryset=m.Person.objects.filter(household=instance,status='normal')
        form.fields['head'].required=True
        for name in ['poverty','allowance','special','disabled','veteran']:
            form.fields[name].disabled=True
            form.fields[name].help_text='根据有效家庭成员的民生标签和保障台账自动汇总。'
    if config.model==m.PartyProfile and instance: form.fields['service_grids'].initial=instance.assignments.filter(deleted_at__isnull=True).values_list('grid_id',flat=True)
    if config.model==m.PartyProfile and instance: form.initial['skills']=instance.skills.split(',') if instance.skills else []
    if config.model==m.Person:
        if instance:form.fields.pop('entry_kind',None)
        form.fields['household'].queryset=m.Household.objects.filter(head__isnull=False)
        form.fields['political'].help_text='选择中共党员或中共预备党员后自动加入党员名册，专属资料可稍后补充。'
    if config.model==m.PartyProfile:
        form.fields['person'].queryset=m.Person.objects.filter(status='normal')
        for name in ['joined','branch']:
            form.fields[name].help_text='资料暂缺时可留空，党员名册会显示待补充。'
    if config.model==m.Site:
        form.fields['category']=forms.ChoiceField(label='对象类型',choices=[(x,x) for x in dict.fromkeys(SAFETY_TYPES+FIRE_TYPES)])
    if config.model==m.WelfareCase: form.fields['tag'].queryset=m.Tag.objects.filter(welfare=True)
    if config.model==m.Inspection:
        import json
        form.fields['site'].widget.attrs['data-site-kinds']=json.dumps({str(s.pk):s.kind for s in m.Site.objects.all()})
        raw_site=data.get('site') if data else (instance.site_id if instance else kwargs.get('initial',{}).get('site'))
        try: site_id=int(raw_site) if raw_site else None
        except (TypeError,ValueError): site_id=None
        kind=m.Site.objects.filter(pk=site_id).values_list('kind',flat=True).first() if site_id else None
        for item in m.ChecklistItem.objects.filter(**({'kind':kind} if kind else {})):
            form.fields[f'check_{item.pk}']=forms.ChoiceField(label=f'检查项 · {item.text}',choices=[('yes','正常'),('no','异常'),('na','不适用')],initial='yes',widget=forms.Select(attrs={'data-check-kind':item.kind}))
    if hasattr(config.model,'all_objects'):
        unique_fields=[f for f in config.model._meta.fields if f.unique and f.name in form.fields and not (config.model==m.Person and f.name=='identity')]
        if unique_fields:
            prev_clean=form.clean
            def clean_with_soft_deleted():
                cleaned=prev_clean()
                for f in unique_fields:
                    val=cleaned.get(f.name)
                    if val not in (None,''):
                        dup=config.model.all_objects.filter(**{f.name:val},deleted_at__isnull=False)
                        if instance:dup=dup.exclude(pk=instance.pk)
                        if dup.exists():form.add_error(f.name,f'该{f.verbose_name}已存在于已作废记录中，请先恢复或更换。')
                return cleaned
            form.clean=clean_with_soft_deleted
    if config.model==m.CertificateTemplate:
        original_clean=form.clean
        def clean():
            cleaned=original_clean()
            import string
            try:
                for _,field,spec,conversion in string.Formatter().parse(cleaned.get('body','')):
                    if field is not None and (field not in ['name','sex','identity','household','grid','address','purpose','recipient','date'] or spec or conversion):
                        form.add_error('body','模板只允许说明中的简单变量占位符，不支持表达式或格式指令。')
            except ValueError: form.add_error('body','占位符花括号未正确闭合。')
            return cleaned
        form.clean=clean
    return form

class NewHouseholdForm(forms.Form):
    def __init__(self,data=None,*args,**kwargs):
        if data is not None:
            data=data.copy();data['identity']=unicodedata.normalize('NFKC',str(data.get('identity',''))).strip().upper()
        super().__init__(data,*args,**kwargs)
    grid=forms.ModelChoiceField(label='所属网格',queryset=m.Grid.objects.all())
    group=forms.ModelChoiceField(label='村民组',queryset=m.VillagerGroup.objects.all())
    drum=forms.ChoiceField(label='鼓楼片区',choices=m.DRUMS)
    address=forms.CharField(label='户籍地址',max_length=250)
    contact=forms.CharField(label='联系电话',max_length=11,required=False,validators=[m.phone])
    name=forms.CharField(label='户主姓名',max_length=60)
    sex=forms.ChoiceField(label='性别',choices=[('M','男'),('F','女')])
    identity=forms.CharField(label='户主身份证号',validators=[m.identity])
    birth_date=forms.DateField(label='出生日期',widget=DateInput())
    political=forms.ChoiceField(label='户主政治面貌',choices=m.POLITICAL,initial='群众')
    def clean_identity(self):return self.cleaned_data['identity'].strip().upper()
    def clean(self):
        data=super().clean()
        if data.get('identity') and data.get('birth_date') and data['identity'][6:14]!=data['birth_date'].strftime('%Y%m%d'): self.add_error('birth_date','出生日期与身份证不一致。')
        if data.get('identity'):
            existing=m.Person.all_objects.filter(identity=data['identity']).select_related('household').first()
            if existing:self.add_error('identity',f'该身份证号已登记在户[{existing.household.code}]中，请核实原档案。')
        return data

class UploadForm(forms.Form):
    file=forms.FileField(label='选择文件')
    category=forms.CharField(label='资料类别',max_length=80,initial='业务附件')
    caption=forms.CharField(label='说明',max_length=250,required=False)

class ImportForm(forms.Form):
    kind=forms.ChoiceField(label='导入用途',choices=[('people','村民档案（按户部分成功）'),('insurance','年度医保名单比对（不自动覆盖）')])
    year=forms.IntegerField(label='比对年度',initial=date.today().year,min_value=2000,max_value=2200)
    file=forms.FileField(label='Excel 文件（xlsx）')

class BackupConfigForm(forms.Form):
    mirror_path=forms.CharField(label='异机共享目录或移动硬盘目录',max_length=500,required=False,
        help_text=r'例如 \\备用电脑\村务备份 或 F:\村务备份。请使用独立设备；留空表示尚未配置。')

class IssueForm(forms.Form):
    template=forms.ModelChoiceField(label='证明类型',queryset=m.CertificateTemplate.objects.all())
    person=forms.ModelChoiceField(label='村民',queryset=m.Person.objects.filter(status='normal'))
    purpose=forms.CharField(label='证明用途',max_length=250)
    recipient=forms.CharField(label='接收单位',max_length=160,required=False)

class AccountForm(forms.Form):
    username=forms.RegexField(label='登录账号',regex=r'^[a-zA-Z0-9_]{3,30}$',help_text='3—30位字母、数字、下划线')
    display_name=forms.CharField(label='姓名',max_length=50)
    position=forms.CharField(label='职务',max_length=80,required=False)
    password=forms.CharField(label='初始密码',widget=forms.PasswordInput)

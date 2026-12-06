from datetime import date
from django import forms
from django.core.exceptions import ValidationError
from . import models as m
from .registry import MODULES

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
    widgets={f.name:DateInput(format='%Y-%m-%d') for f in config.model._meta.fields if isinstance(f,m.models.DateField) and not isinstance(f,m.models.DateTimeField)}
    widgets.update({f.name:forms.Textarea(attrs={'rows':3}) for f in config.model._meta.fields if isinstance(f,m.models.TextField)})
    Base=forms.modelform_factory(config.model,fields=config.fields,widgets=widgets)
    Form=type('BusinessForm',(Base,),extra)
    form=Form(data=data,instance=instance,**kwargs)
    for name,field in form.fields.items():
        if isinstance(field,forms.ModelChoiceField):
            model=field.queryset.model
            if hasattr(model,'deleted_at'): field.queryset=field.queryset.filter(deleted_at__isnull=True)
    if config.model==m.Household and instance:
        form.fields['head'].queryset=m.Person.objects.filter(household=instance,status='normal')
        form.fields['head'].required=True
    if config.model==m.PartyProfile and instance: form.fields['service_grids'].initial=instance.assignments.filter(deleted_at__isnull=True).values_list('grid_id',flat=True)
    if config.model==m.PartyProfile and instance: form.initial['skills']=instance.skills.split(',') if instance.skills else []
    if config.model==m.Person:
        form.fields['household'].queryset=m.Household.objects.filter(head__isnull=False)
    if config.model==m.WelfareCase: form.fields['tag'].queryset=m.Tag.objects.filter(welfare=True)
    if config.model==m.Inspection:
        site_id=(data.get('site') if data else instance.site_id if instance else None)
        kind=m.Site.objects.filter(pk=site_id).values_list('kind',flat=True).first() if site_id else None
        for item in m.ChecklistItem.objects.filter(**({'kind':kind} if kind else {})):
            form.fields[f'check_{item.pk}']=forms.ChoiceField(label=f'检查项 · {item.text}',choices=[('yes','正常'),('no','异常'),('na','不适用')],initial='yes')
    if config.model==m.CertificateTemplate:
        original_clean=form.clean
        def clean():
            cleaned=original_clean()
            import string
            try:
                for _,field,spec,conversion in string.Formatter().parse(cleaned.get('body','')):
                    if field and (field not in ['name','sex','identity','household','grid','address','purpose','recipient','date'] or spec or conversion):
                        form.add_error('body','模板只允许说明中的简单变量占位符，不支持表达式或格式指令。')
            except ValueError: form.add_error('body','占位符花括号未正确闭合。')
            return cleaned
        form.clean=clean
    return form

class NewHouseholdForm(forms.Form):
    grid=forms.ModelChoiceField(label='所属网格',queryset=m.Grid.objects.all())
    group=forms.ModelChoiceField(label='村民组',queryset=m.VillagerGroup.objects.all())
    drum=forms.ChoiceField(label='鼓楼片区',choices=m.DRUMS)
    address=forms.CharField(label='户籍地址',max_length=250)
    contact=forms.CharField(label='联系电话',max_length=11,required=False,validators=[m.phone])
    name=forms.CharField(label='户主姓名',max_length=60)
    sex=forms.ChoiceField(label='性别',choices=[('M','男'),('F','女')])
    identity=forms.CharField(label='户主身份证号',validators=[m.identity])
    birth_date=forms.DateField(label='出生日期',widget=DateInput())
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

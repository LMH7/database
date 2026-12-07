"""Translate audit snapshots using field metadata, without rewriting immutable logs."""
import json
from django.apps import apps
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from .registry import MODULES

MODEL_LABELS={c.model._meta.model_name:c.title for c in MODULES.values()}
MODEL_LABELS.update(user='干部账号',audit='操作日志',importbatch='Excel导入批次',system='系统维护',submission='提交记录')
LEGACY_ACTIONS={'隐患assign':'指派整改','隐患rectify':'标记已整改','隐患close':'复查关闭','隐患reopen':'复查退回',
                '账号reset':'重置账号密码','账号disable':'停用账号','账号enable':'启用账号'}

def model_label(name):return MODEL_LABELS.get(name,'历史业务记录')
def action_label(action):return LEGACY_ACTIONS.get(action,action)

def snapshot_field(model,name):
    for field in model._meta.get_fields():
        if name in [field.name,getattr(field,'attname',None)]:return field
    return None

def audit_value(field,value):
    if value is None or value=='' or value==[]:return '未填写'
    if isinstance(value,bool):return '是' if value else '否'
    if field:
        if field.choices:return str(dict(field.flatchoices).get(value,value))
        if field.is_relation:
            manager=getattr(field.related_model,'all_objects',field.related_model._default_manager)
            values=value if isinstance(value,list) else [value]
            objects={str(o.pk):str(o) for o in manager.filter(pk__in=values)}
            return '、'.join(objects.get(str(v),f'历史记录#{v}') for v in values)
        if field.get_internal_type()=='DateTimeField' and isinstance(value,str):
            parsed=parse_datetime(value)
            if parsed:
                if timezone.is_aware(parsed):parsed=timezone.localtime(parsed)
                return parsed.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(value,list) and all(isinstance(v,dict) and 'item' in v for v in value):
        return '；'.join(str(v['item'])+'：'+{'yes':'正常','no':'异常','na':'不适用'}.get(v.get('result'),str(v.get('result',''))) for v in value)
    if isinstance(value,(dict,list)):return json.dumps(value,ensure_ascii=False)
    return str(value)

def history_changes(model,log):
    changes=[]
    for name,value in log.after.items():
        if name in ['id','updated_at','version','password'] or log.before.get(name)==value:continue
        field=snapshot_field(model,name)
        label=str(field.verbose_name) if field else '历史补充信息'
        changes.append(f'{label}：{audit_value(field,log.before.get(name))} → {audit_value(field,value)}')
    return '；'.join(changes)[:2400] or '已记录本次操作。'

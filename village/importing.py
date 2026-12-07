from collections import defaultdict, Counter
from datetime import date, datetime
from io import BytesIO
from django.core.exceptions import ValidationError
from django.db import transaction, IntegrityError
from openpyxl import Workbook, load_workbook
from . import models as m
from .services import audit, sync_person
from .validators import identity
from .choices import RELATIONS,POLITICAL,EDUCATION,MARITAL,DISABILITY_TYPES,DISABILITY_LEVELS,ETHNICITIES
import unicodedata

REQUIRED_HEADERS=['户编号','网格编号','村民组','鼓楼片区','户籍地址','姓名','性别','身份证号','出生日期','与户主关系']
OPTIONAL_FIELDS={'民族':'ethnicity','政治面貌':'political','文化程度':'education','婚姻状况':'marital','健康状况':'health',
    '残疾类别':'disability_type','残疾等级':'disability_level','实际居住地址':'residence','银行账号':'bank_account'}
HEADERS=REQUIRED_HEADERS+['手机号','民生标签']+list(OPTIONAL_FIELDS)

def normalized(value):return unicodedata.normalize('NFKC',str(value or '')).strip()

def people_template():
    wb=load_workbook(BytesIO(workbook_bytes(HEADERS,[])));ws=wb.active;ws.title='村民档案'
    options={'性别':['男','女'],'与户主关系':[v for v,_ in RELATIONS],'政治面貌':[v for v,_ in POLITICAL],
        '文化程度':[v for v,_ in EDUCATION],'婚姻状况':[v for v,_ in MARITAL],'残疾类别':[v for v,_ in DISABILITY_TYPES],
        '残疾等级':[v for v,_ in DISABILITY_LEVELS],'民族':[v for v,_ in ETHNICITIES],
        '鼓楼片区':['仁','义','礼','智','信'],'健康状况':['健康','一般','残疾','其他'],
        '网格编号':list(m.Grid.objects.order_by('code').values_list('code',flat=True)),
        '村民组':list(m.VillagerGroup.objects.values_list('name',flat=True))}
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.utils import get_column_letter
    values=wb.create_sheet('选项');values.sheet_state='hidden'
    for index,(label,items) in enumerate(options.items(),1):
        if not items:continue
        col=get_column_letter(index)
        for row,value in enumerate(items,1):values.cell(row,index,value)
        rule=DataValidation(type='list',formula1=f"'选项'!${col}$1:${col}${len(items)}",allow_blank=True)
        rule.errorTitle='请选择固定选项';rule.error='请从下拉列表选择，不要自行填写类别。';rule.showErrorMessage=True
        ws.add_data_validation(rule);target=get_column_letter(HEADERS.index(label)+1);rule.add(f'{target}2:{target}20001')
    for label in ['身份证号','手机号','银行账号','户编号','网格编号']:
        col=HEADERS.index(label)+1
        for row in range(2,1002):ws.cell(row,col).number_format='@'
    guide=wb.create_sheet('填写说明')
    for row in [ ['项目','说明'],['必填列','、'.join(REQUIRED_HEADERS)],['重复处理','按身份证去重；相同记录跳过，字段冲突报错；整户失败可修正后重导。'],
        ['党员联动','政治面貌选中共党员/中共预备党员后自动加入名册，入党日期、支部等在党务管理补充。'],
        ['民政联动','民生标签用中文逗号分隔；须使用系统已有标签；自动生成对应保障台账。'],
        ['医保联动','新村民自动建立本年度状态不明记录，年度名单比对不会直接覆盖缴费状态。'],
        ['身份证格式','身份证、手机号、银行账号须使用文本格式，不得粘贴科学计数法或公式。'],
        ['日期格式','出生日期填写YYYY-MM-DD或Excel日期。'],['历史数据','已删除记录不会因导入自动恢复，请先人工核对后恢复。'] ]:guide.append(row)
    guide.column_dimensions['A'].width=18;guide.column_dimensions['B'].width=105
    out=BytesIO();wb.save(out);return out.getvalue()

def workbook_bytes(headers,rows):
    wb=Workbook();ws=wb.active;ws.title='数据'
    ws.append(headers)
    for row in rows:
        ws.append([str(v) if isinstance(v,(dict,list)) else v for v in row])
        # Never emit Excel formulas from untrusted business strings.
        for cell in ws[ws.max_row]:
            if cell.data_type=='f' or (isinstance(cell.value,str) and cell.value.startswith(('=','+','-','@'))):
                cell.data_type='s'
    from openpyxl.styles import Font,PatternFill,Alignment
    for cell in ws[1]: cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='16675D');cell.alignment=Alignment(vertical='center')
    ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width=min(45,max(14,len(str(col[0].value))*2+4))
    out=BytesIO();wb.save(out);return out.getvalue()

def read_rows(upload,required):
    if upload.size>10*1024*1024 or not upload.name.lower().endswith('.xlsx'): raise ValidationError('请上传10MB以内的xlsx文件。')
    import zipfile
    try:
        with zipfile.ZipFile(upload) as z:
            if sum(x.file_size for x in z.infolist())>60*1024*1024: raise ValidationError('Excel解压后过大。')
        upload.seek(0);wb=load_workbook(upload,read_only=True,data_only=False)
        ws=wb.active
        if ws.max_row>20001: raise ValidationError('单次导入最多20000行。')
        iterator=ws.iter_rows(values_only=True);headers=[str(x).strip() if x is not None else '' for x in next(iterator)]
        if len([h for h in headers if h])!=len(set(h for h in headers if h)):raise ValidationError('Excel列名重复，请使用标准模板。')
        if not set(required).issubset(headers): raise ValidationError('缺少列：'+','.join(set(required)-set(headers)))
        rows=[]
        for index,values in enumerate(iterator,2):
            if all(x is None for x in values):continue
            row={k:normalized(v) for k,v in zip(headers,values) if k}
            for label in ['身份证号','手机号','银行账号']:
                if label in headers:
                    idx=headers.index(label)
                    if idx<len(values) and isinstance(values[idx],(int,float)):
                        row['_error']=f'{label}必须为文本格式，数字格式可能丢失精度，请核对原始值后重新填写。'
            if any(isinstance(v,str) and v.startswith('=') for v in values):row['_error']='导入不接受公式，请粘贴为文本值。'
            if '身份证号' in row:row['身份证号']=row['身份证号'].upper()
            row['_row']=index;rows.append(row)
        wb.close();return rows
    except (zipfile.BadZipFile,KeyError,StopIteration,ValueError) as e: raise ValidationError('Excel格式无法读取，请使用下载的模板。') from e

def parse_date(value):
    if isinstance(value,date):return value
    return datetime.strptime(str(value)[:10],'%Y-%m-%d').date()

def import_people(upload,actor):
    rows=read_rows(upload,REQUIRED_HEADERS);groups=defaultdict(list);results=[]
    identities=defaultdict(list)
    for row in rows:identities[row['身份证号']].append(row)
    conflicts=set()
    for duplicate_rows in identities.values():
        fingerprints={tuple((k,v) for k,v in sorted(r.items()) if not k.startswith('_')) for r in duplicate_rows}
        if len(fingerprints)>1:
            for row in duplicate_rows:conflicts.add(row['户编号'])
    for row in rows: groups[row['户编号']].append(row)
    for code,group in groups.items():
        try:
            with transaction.atomic():
                if not code or len(code)>40:raise ValidationError('户编号不能为空且最多40字符。')
                if code in conflicts:raise ValidationError('本文件中同一身份证出现不同内容或不同户编号，相关户均未导入，请先核对。')
                first=group[0];grid=m.Grid.objects.select_for_update().get(code=first['网格编号']);vg=m.VillagerGroup.objects.get(name=first['村民组'])
                h=m.Household.all_objects.select_for_update().filter(code=code).first();new_household=h is None
                if h and h.deleted_at:raise ValidationError('该户已作废，请人工恢复后再导入。')
                if not h:
                    h=m.Household(code=code,grid=grid,group=vg,drum=first['鼓楼片区'],address=first['户籍地址'])
                    h.full_clean(exclude=['head']);h.save()
                elif h.grid_id!=grid.pk or h.group_id!=vg.pk or h.drum!=first['鼓楼片区'] or h.address!=first['户籍地址']:
                    raise ValidationError('户归属或户籍地址与现有记录冲突，不能通过导入覆盖。')
                pending=[];seen=set()
                for row in group:
                    if row.get('_error'):raise ValidationError(f'第{row["_row"]}行：{row["_error"]}')
                    if any(row[k]!=first[k] for k in ['网格编号','村民组','鼓楼片区','户籍地址']):raise ValidationError('同一户各行的归属和地址必须一致。')
                    idno=row['身份证号'].upper();identity(idno)
                    if idno in seen:
                        pending.append({'行号':row['_row'],'结果':'跳过','说明':'本文件内相同身份证和相同内容重复，仅处理一次','身份证号':idno});continue
                    seen.add(idno)
                    existing=m.Person.all_objects.select_for_update().filter(identity=idno).first()
                    fields={'name':row['姓名'],'sex':{'男':'M','女':'F'}.get(row['性别'],row['性别']),
                        'birth_date':parse_date(row['出生日期']),'relation':row['与户主关系']}
                    fields.update({name:row[label] for label,name in OPTIONAL_FIELDS.items() if row.get(label)})
                    if row.get('手机号'):fields['phone']=row['手机号']
                    labels={s.strip() for s in row.get('民生标签','').replace('，',',').split(',') if s.strip()}
                    tags=list(m.Tag.objects.filter(name__in=labels))
                    if len(tags)!=len(labels):raise ValidationError('未知民生标签：'+'、'.join(labels-{t.name for t in tags}))
                    if existing:
                        if existing.household_id!=h.pk or existing.name!=row['姓名'] or existing.deleted_at:raise ValidationError(f'身份证已登记在户[{existing.household.code}]，或档案已作废。')
                        differences=[str(m.Person._meta.get_field(k).verbose_name) for k,v in fields.items() if getattr(existing,k)!=v]
                        if labels and labels!=set(existing.tags.values_list('name',flat=True)):differences.append('民生标签')
                        if differences:raise ValidationError('相同身份证已有档案，但以下字段不一致：'+'、'.join(differences)+'；请到原档案核实修改，导入不会覆盖。')
                        sync_person(existing,None,actor,{})
                        pending.append({'行号':row['_row'],'结果':'跳过','说明':'相同人员已登记，未覆盖','身份证号':idno});continue
                    p=m.Person(identity=idno,household=h,**fields)
                    p.full_clean();p.save()
                    p.tags.set(tags)
                    if p.relation=='户主':
                        if h.head_id:raise ValidationError('同一户出现两个户主。')
                        h.head=p
                    sync_person(p,None,actor,{});audit(actor,'Excel新增人员',p)
                    event=m.PopulationEvent.objects.create(person=p,kind='in',date=p.change_date,description='Excel导入 / 补登档案')
                    audit(actor,'Excel登记来源',event)
                    pending.append({'行号':row['_row'],'结果':'成功','说明':'已登记','身份证号':idno})
                if not h.head_id:raise ValidationError('本户缺少户主，整户不导入。')
                h.full_clean();h.save()
                if new_household:audit(actor,'Excel导入户',h)
                from .services import sync_household_flags
                sync_household_flags(h.pk,actor)
                results.extend(pending)
        except (ValidationError,ValueError,IntegrityError,m.Grid.DoesNotExist,m.VillagerGroup.DoesNotExist) as exc:
            message='；'.join(exc.messages) if isinstance(exc,ValidationError) else '日期、组织归属或唯一性校验失败，请核对模板。'
            results.extend({'行号':r['_row'],'结果':'失败','说明':message,'身份证号':r['身份证号']} for r in group)
    batch=m.ImportBatch.objects.create(kind='people',filename=upload.name,results=results,creator=actor)
    audit(actor,'档案导入',batch,reason=f'{len(rows)}行，按户部分提交');return batch

def compare_insurance(upload,year,actor):
    rows=read_rows(upload,['身份证号']);counts=Counter(r['身份证号'].upper() for r in rows);results=[];seen=set()
    people={p.identity:p for p in m.Person.objects.filter(status='normal').select_related('household__grid')}
    current={i.person_id:i for i in m.Insurance.objects.filter(year=year)}
    for row in rows:
        idno=row['身份证号'].upper()
        base={'行号':row['_row'],'身份证号':idno,'年度':year}
        if row.get('_error'):
            results.append({**base,'结果':'异常','说明':row['_error']});continue
        try:identity(idno)
        except ValidationError:
            results.append({**base,'结果':'异常','说明':'身份证非法'});continue
        if counts[idno]>1:
            results.append({**base,'结果':'异常','说明':'外部名单身份证重复，需人工核对'});seen.add(idno);continue
        seen.add(idno);person=people.get(idno)
        if not person:results.append({**base,'结果':'异常','说明':'未匹配有效档案或档案已注销'});continue
        ins=current.get(person.pk);status=ins.status if ins else 'unknown'
        if status=='insured':result,notes='一致','名单中有且系统已参保'
        elif status=='uninsured':result,notes='需核实','名单中有但系统未参保'
        else:result,notes='异常','系统为免缴/状态不明或尚无年度记录，需核实'
        results.append({**base,'姓名':person.name,'网格':person.household.grid.code,'结果':result,'说明':notes})
    for idno,p in people.items():
        if idno not in seen:
            ins=current.get(p.pk)
            results.append({'身份证号':idno,'姓名':p.name,'年度':year,'网格':p.household.grid.code,'结果':'待排查','说明':'系统内有但外部名单无；不直接认定漏保'+('（已登记职工医保）' if ins and ins.kind=='职工医保' else '')})
    batch=m.ImportBatch.objects.create(kind='insurance',filename=upload.name,year=year,results=results,creator=actor)
    audit(actor,'医保年度比对',batch,reason='只生成核对结果，不覆盖业务状态');return batch

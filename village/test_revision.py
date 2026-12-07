import hashlib
import json
import tempfile
import uuid
import zipfile
from datetime import date
from io import BytesIO
from pathlib import Path
from django import forms
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import transaction,IntegrityError,connection
from django.test import TestCase,override_settings
from django.utils import timezone
from openpyxl import load_workbook
from . import models as m
from .forms import model_form
from .services import persist,soft_delete,restore_version,visible_records,snapshot
from .importing import HEADERS,workbook_bytes,import_people,people_template,compare_insurance
from .validators import make_identity
from .analytics import dashboard_data
from .backup import configure_backup,replicate_backup,backup_status,verify_backup

class RevisionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();folder=Path(cls.temp.name)
        cls.data=folder/'data';cls.data.mkdir();cls.mirror=folder/'independent-device';cls.mirror.mkdir()
        cls.override=override_settings(DATA_DIR=cls.data,MEDIA_ROOT=cls.data/'uploads',BACKUP_ROOT=cls.data/'backups')
        cls.override.enable();super().setUpClass()
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass();cls.override.disable();cls.temp.cleanup()
    @classmethod
    def setUpTestData(cls):
        call_command('seed_demo',password='VillageDemo2026!',verbosity=0)
        m.User.objects.update(must_change_password=False);cls.user=m.User.objects.get(username='cadre')
    def setUp(self):
        self.client.force_login(self.user)
        for name in ['backup-config.json','backup-mirror-status.json']:(self.data/name).unlink(missing_ok=True)
    def payload(self,key,obj):return {name:field.value() for name,field in model_form(key,instance=obj)._bound_items()}
    def update(self,key,obj,**values):
        payload=self.payload(key,obj);payload.update(values);f=model_form(key,payload,instance=obj)
        self.assertTrue(f.is_valid(),f.errors);return persist(f,self.user,obj.version)
    def row(self,code='REVIEW-001',idno=None,**values):
        row={'户编号':code,'网格编号':'01','村民组':'示例第1村民组','鼓楼片区':'仁','户籍地址':'批量导入测试地址',
             '姓名':'批量测试户主','性别':'男','身份证号':idno or make_identity(910,date(1987,3,4)),
             '出生日期':'1987-03-04','与户主关系':'户主'}
        row.update(values);return [row.get(k,'') for k in HEADERS]
    def import_rows(self,rows):return import_people(SimpleUploadedFile('bulk.xlsx',workbook_bytes(HEADERS,rows)),self.user)
    def fake_backup(self):
        from django.conf import settings
        settings.BACKUP_ROOT.mkdir(parents=True,exist_ok=True);p=settings.BACKUP_ROOT/'village-20261207-120000-123456.zip'
        content=b'-- test database only\n';manifest={'version':1,'engine':'postgresql','database':'database.sql','files':{'database.sql':hashlib.sha256(content).hexdigest()}}
        with zipfile.ZipFile(p,'w') as z:z.writestr('database.sql',content);z.writestr('manifest.json',json.dumps(manifest))
        return p
    def test_visible_import_delete_and_removed_scene(self):
        home=self.client.get('/');self.assertContains(home,'Excel 批量导入');self.assertContains(home,'数据备份与恢复')
        for text in ['把今天的村务','一处更新，多处复用','演示环境 ·','离线村落']:self.assertNotContains(home,text)
        self.assertEqual(self.client.get('/map/').status_code,404);self.assertEqual(self.client.get('/map/data/').status_code,404)
        self.assertNotIn('village_building',connection.introspection.table_names())
        listing=self.client.get('/records/people/');self.assertContains(listing,'Excel 批量导入');self.assertContains(listing,'删除 / 作废')
        p=m.Person.objects.filter(relation='子女').first();self.assertEqual(self.client.get(f'/records/people/{p.pk}/delete/').status_code,200)
    def test_controlled_vocabularies_and_invalid_fields(self):
        for name,count in [('relation',9),('political',13),('disability_type',7),('disability_level',4)]:
            self.assertEqual(len(m.Person._meta.get_field(name).choices),count)
            self.assertIsInstance(model_form('people').fields[name],forms.ChoiceField)
        p=m.Person.objects.filter(relation='子女').first();d=self.payload('people',p);d.update(health='残疾',disability_type='随意类别',disability_level='中度')
        form=model_form('people',d,instance=p);self.assertFalse(form.is_valid());self.assertIn('disability_type',form.errors);self.assertIn('disability_level',form.errors)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():m.Person.objects.filter(pk=p.pk).update(political='随意政治面貌')
    def test_template_has_dropdowns_text_ids_and_party_fields(self):
        wb=load_workbook(BytesIO(people_template()));ws=wb.active;headers=[c.value for c in ws[1]]
        self.assertIn('政治面貌',headers);self.assertIn('残疾等级',headers);self.assertIn('填写说明',wb.sheetnames)
        self.assertGreaterEqual(len(ws.data_validations.dataValidation),10)
        self.assertEqual(ws.cell(2,headers.index('身份证号')+1).number_format,'@')
    def test_identical_duplicate_rows_and_repeated_file(self):
        row=self.row(**{'政治面貌':'中共党员','民生标签':'低保对象'})
        first=self.import_rows([row,row]);self.assertEqual([r['结果'] for r in first.results],['成功','跳过'])
        h=m.Household.objects.get(code='REVIEW-001');p=h.head
        self.assertEqual(m.Person.objects.filter(identity=p.identity).count(),1)
        self.assertEqual(m.PartyProfile.objects.filter(person=p).count(),1);self.assertEqual(m.WelfareCase.objects.filter(person=p).count(),1)
        self.assertEqual(m.Insurance.objects.filter(person=p,year=timezone.localdate().year,status='unknown').count(),1)
        h.refresh_from_db();self.assertTrue(h.allowance)
        before=(m.Household.objects.count(),m.Person.objects.count(),m.PartyProfile.objects.count(),m.WelfareCase.objects.count(),m.Insurance.objects.count())
        second=self.import_rows([row,row]);self.assertTrue(all(r['结果']=='跳过' for r in second.results))
        self.assertEqual(before,(m.Household.objects.count(),m.Person.objects.count(),m.PartyProfile.objects.count(),m.WelfareCase.objects.count(),m.Insurance.objects.count()))
    def test_conflicting_same_identity_across_households_rejected(self):
        result=self.import_rows([self.row(code='CONFLICT-A'),self.row(code='CONFLICT-B')])
        self.assertTrue(all(r['结果']=='失败' for r in result.results));self.assertFalse(m.Household.objects.filter(code__in=['CONFLICT-A','CONFLICT-B']).exists())
    def test_existing_identity_with_different_fields_not_silently_skipped(self):
        row=self.row();self.import_rows([row]);changed=self.row(**{'性别':'女'})
        result=self.import_rows([changed]);self.assertEqual(result.results[0]['结果'],'失败')
        self.assertIn('性别',result.results[0]['说明']);self.assertEqual(m.Person.objects.get(identity=row[7]).sex,'M')
    def test_lowercase_x_normalized_without_duplicate(self):
        idno=next(make_identity(i,date(1987,3,4)) for i in range(999) if make_identity(i,date(1987,3,4)).endswith('X'))
        first=self.import_rows([self.row(idno=idno.lower())]);self.assertEqual(first.results[0]['结果'],'成功')
        again=self.import_rows([self.row(idno=' '+idno+' ')]);self.assertEqual(again.results[0]['结果'],'跳过')
        self.assertEqual(m.Person.objects.filter(identity=idno).count(),1)
    def test_numeric_identity_and_formulas_rejected(self):
        row=self.row();row[7]=int(row[7]) if row[7].isdigit() else 522631198703040011
        result=self.import_rows([row]);self.assertEqual(result.results[0]['结果'],'失败');self.assertIn('文本格式',result.results[0]['说明'])
        row=self.row();row[5]='=1+1';result=self.import_rows([row]);self.assertEqual(result.results[0]['结果'],'失败')
    def test_insurance_numeric_identity_is_an_error(self):
        record=m.Insurance.objects.exclude(person__identity__endswith='X').first();before=record.status
        content=workbook_bytes(['身份证号'],[[int(record.person.identity)]])
        result=compare_insurance(SimpleUploadedFile('insurance.xlsx',content),record.year,self.user)
        self.assertEqual(result.results[0]['结果'],'异常');self.assertIn('文本格式',result.results[0]['说明'])
        record.refresh_from_db();self.assertEqual(record.status,before)
    def test_archived_household_cannot_reimport_to_create_duplicates(self):
        row=self.row();self.import_rows([row]);h=m.Household.objects.get(code='REVIEW-001');soft_delete(h,self.user,'误登记')
        result=self.import_rows([row]);self.assertEqual(result.results[0]['结果'],'失败');self.assertEqual(m.Person.all_objects.filter(identity=row[7]).count(),1)
    def test_political_edit_add_category_change_remove_and_return(self):
        p=m.Person.objects.filter(relation='子女').first();baseline=dashboard_data()['party_count']
        p=self.update('people',p,political='中共党员');party=m.PartyProfile.objects.get(person=p)
        self.assertIsNone(party.joined);self.assertIsNone(party.branch_id);self.assertEqual(party.assignments.count(),1)
        self.assertEqual(dashboard_data()['party_count'],baseline+1)
        p.refresh_from_db();p=self.update('people',p,political='中共预备党员');party.refresh_from_db();self.assertEqual(party.category,'预备')
        p.refresh_from_db();p=self.update('people',p,political='群众');self.assertFalse(visible_records(m.PartyProfile).filter(person=p).exists())
        self.assertEqual(dashboard_data()['party_count'],baseline);self.assertTrue(m.PendingReview.objects.filter(person=p,module='party',resolved=False).exists())
        p.refresh_from_db();self.update('people',p,political='中共党员');self.assertEqual(m.PartyProfile.all_objects.filter(person=p).count(),1)
    def test_party_edit_updates_source_political(self):
        party=m.PartyProfile.objects.first();self.update('party',party,category='预备');party.person.refresh_from_db();self.assertEqual(party.person.political,'中共预备党员')
    def test_delete_restore_member_and_household_update_all_lists(self):
        p=m.Person.objects.filter(relation='子女').first();p=self.update('people',p,political='中共党员')
        soft_delete(p,self.user,'删除重复录入')
        for model in [m.PartyProfile,m.Insurance]:self.assertFalse(visible_records(model).filter(person=p).exists())
        restore_version(m.Person,p.pk,self.user);self.assertTrue(visible_records(m.PartyProfile).filter(person=p).exists())
        h=m.Household.objects.get(pk=p.household_id);soft_delete(h,self.user,'整户归档')
        for model in [m.PartyProfile,m.Insurance,m.WelfareCase]:self.assertFalse(visible_records(model).filter(person__household=h).exists())
        restore_version(m.Household,h.pk,self.user);self.assertTrue(visible_records(m.PartyProfile).filter(person=p).exists())
    def test_household_head_change_and_history_restore_relations(self):
        h=m.Household.objects.first();original=h.head;new=h.members.exclude(pk=original.pk).first()
        h=self.update('households',h,head=new.pk);original.refresh_from_db();new.refresh_from_db()
        self.assertEqual((original.relation,new.relation),('其他','户主'))
        log=m.Audit.objects.filter(model='household',object_id=h.pk,action='修改').first();restore_version(m.Household,h.pk,self.user,log.pk)
        original.refresh_from_db();new.refresh_from_db();self.assertEqual((original.relation,new.relation),('户主','其他'))
    def test_welfare_status_and_household_flags_sync(self):
        p=m.Person.objects.filter(relation='子女').first();tag=m.Tag.objects.get(name='低保对象')
        p=self.update('people',p,tags=[tag.pk]);case=m.WelfareCase.objects.get(person=p,tag=tag);h=p.household;h.refresh_from_db();self.assertTrue(h.allowance)
        self.update('welfare',case,status='exited');p.refresh_from_db();self.assertFalse(p.tags.filter(pk=tag.pk).exists())
    def test_password_and_audit_are_chinese(self):
        response=self.client.post('/password/',{'old_password':'wrong','new_password1':'short','new_password2':'different'})
        self.assertContains(response,'原密码不正确');self.assertContains(response,'两次输入的新密码不一致');self.assertNotContains(response,'Your old password')
        p=m.Person.objects.filter(relation='子女').first();self.update('people',p,name='中文历史测试')
        response=self.client.get(f'/records/people/{p.pk}/');self.assertContains(response,'姓名：');self.assertNotContains(response,'name:');self.assertNotContains(response,'household_id:')
        self.assertNotContains(self.client.get('/audit/'),'partyprofile #')
    def test_backup_mirror_roundtrip_and_corruption(self):
        p=self.fake_backup();configure_backup(str(self.mirror),self.user);result=replicate_backup(p,self.user)
        self.assertTrue(result['ok']);self.assertEqual(p.read_bytes(),(self.mirror/p.name).read_bytes());self.assertTrue(backup_status()['mirror_ok'])
        corrupted=self.mirror/'bad.zip';corrupted.write_bytes(b'bad backup')
        with self.assertRaises(ValidationError):verify_backup(corrupted)
    def test_backup_unavailable_device_reported_and_local_kept(self):
        p=self.fake_backup();configure_backup(str(self.mirror),self.user)
        with __import__('unittest.mock',fromlist=['patch']).patch('village.backup.shutil.copyfile',side_effect=OSError('设备断开')):
            result=replicate_backup(p,self.user)
        self.assertFalse(result['ok']);self.assertTrue(p.exists());verify_backup(p);self.assertFalse(backup_status()['protected'])
    def test_backup_download_requires_login_and_is_audited(self):
        p=self.fake_backup();r=self.client.get('/backups/'+p.name+'/');self.assertEqual(r.status_code,200);self.assertEqual(b''.join(r.streaming_content),p.read_bytes())
        self.assertTrue(m.Audit.objects.filter(action='下载完整备份',actor=self.user).exists());self.client.logout()
        self.assertEqual(self.client.get('/backups/'+p.name+'/').status_code,302)
    def test_export_nullable_person_resources_and_sites(self):
        linked=m.Person.objects.first()
        m.Resource.objects.create(code='ZY-LINKED',name='关联村民资源',category='土地',quantity=5,ownership='村集体',usage='租赁',person=linked)
        for key in ['resources','sites']:
            resp=self.client.get(f'/records/{key}/export/')
            self.assertEqual(resp.status_code,200)
            wb=load_workbook(BytesIO(resp.content))
            self.assertGreaterEqual(wb.active.max_row,2)
    def test_restore_deceased_person_and_missing_targets(self):
        p=m.Person.objects.filter(relation='子女').first()
        p=self.update('people',p,status='death',change_reason='病故测试',change_date=str(timezone.localdate()))
        soft_delete(p,self.user,'测试作废后恢复')
        restored=restore_version(m.Person,p.pk,self.user)
        self.assertEqual(restored.status,'death')
        self.assertIsNone(restored.deleted_at)
        r1=self.client.post(f'/records/people/{p.pk}/action/version/',{'audit_id':'999999999'})
        self.assertEqual(r1.status_code,302)
        r2=self.client.post('/hazards/999999999/action/',{'action':'assign','responsible':'张三'})
        self.assertEqual(r2.status_code,302)
        r3=self.client.post('/verifications/999999999/action/',{'action':'approve'})
        self.assertEqual(r3.status_code,302)
    def test_sync_person_restores_deleted_or_exited_welfare_and_insurance(self):
        p=m.Person.objects.filter(relation='子女').first()
        tag=m.Tag.objects.get(name='低保对象')
        p=self.update('people',p,tags=[tag.pk])
        case=m.WelfareCase.objects.get(person=p,tag=tag)
        soft_delete(case,self.user,'误删低保台账')
        p.refresh_from_db()
        p=self.update('people',p,tags=[tag.pk])
        case.refresh_from_db()
        self.assertIsNone(case.deleted_at)
        self.assertEqual(case.status,'active')
        self.update('welfare',case,status='exited')
        p.refresh_from_db()
        p=self.update('people',p,tags=[tag.pk])
        case.refresh_from_db()
        self.assertEqual(case.status,'active')
        ins=m.Insurance.objects.get(person=p,year=timezone.localdate().year)
        soft_delete(ins,self.user,'误删医保')
        p.refresh_from_db()
        self.update('people',p,phone='13812345678')
        ins.refresh_from_db()
        self.assertIsNone(ins.deleted_at)
    def test_analytics_excludes_soft_deleted_parents_and_sites(self):
        from .services import generate_tasks
        baseline_pending=dashboard_data()['pending_count']
        p=m.Person.objects.filter(relation='子女').first()
        p=self.update('people',p,name='待核验删除联动')
        self.assertGreater(dashboard_data()['pending_count'],baseline_pending)
        soft_delete(p,self.user,'作废后不计待核验')
        self.assertEqual(dashboard_data()['pending_count'],baseline_pending)
        grid=m.Grid.objects.order_by('code').first()
        site=m.Site.objects.create(kind='fire',name='临时测试消防点',category='鼓楼',address='测试点位',grid=grid,frequency='monthly',task_start=timezone.localdate())
        generate_tasks()
        before_fire=next(r for r in dashboard_data()['fire_rows'] if r['grid']==str(grid))['due']
        soft_delete(site,self.user,'撤除临时点位')
        after_fire=next(r for r in dashboard_data()['fire_rows'] if r['grid']==str(grid))['due']
        self.assertEqual(after_fire,before_fire-1)
    def test_approve_verification_cannot_resurrect_exited_case(self):
        from .services import approve_verification
        case=m.WelfareCase.objects.first()
        v=m.WelfareVerification.objects.create(case=case,date=timezone.localdate(),conclusion='continue',submitter=self.user)
        self.update('welfare',case,status='exited')
        with self.assertRaises(ValidationError):approve_verification(v.pk,self.user,approve=True)
        approve_verification(v.pk,self.user,approve=False)
        case.refresh_from_db()
        self.assertEqual(case.status,'exited')
    def test_accounts_reset_no_spurious_create_errors(self):
        boss=m.User.objects.get(username='secretary')
        self.client.force_login(boss)
        resp=self.client.post('/accounts/',{'action':'reset','user_id':self.user.pk,'new_password':'short'})
        self.assertEqual(resp.status_code,200)
        self.assertNotContains(resp,'这个字段是必填项')
    def test_audit_pagination_and_elderly_filter_preserved(self):
        from .services import audit
        for i in range(35):audit(self.user,'测试日志分页',reason=f'分页关键字{i}')
        resp=self.client.get('/audit/?q=测试日志分页')
        self.assertContains(resp,'page=2')
        self.assertContains(resp,'q=%E6%B5%8B%E8%AF%95%E6%97%A5%E5%BF%97%E5%88%86%E9%A1%B5')
        elderly=self.client.get('/records/people/?elderly=1')
        self.assertContains(elderly,'name="elderly" value="1"')
    def test_inspection_checklist_filtered_and_template_empty_braces_rejected(self):
        fire_site=m.Site.objects.filter(kind='fire').first()
        m.ChecklistItem.objects.create(kind='safety',text='仅安全检查可见项')
        resp=self.client.get(f'/records/inspections/new/?site={fire_site.pk}')
        self.assertContains(resp,'data-site-kinds')
        self.assertNotContains(resp,'仅安全检查可见项')
        bad_form=model_form('inspections',{'site':'not-an-id'})
        self.assertFalse(bad_form.is_valid())
        tpl_form=model_form('templates',{'name':'空括号模板','body':'测试{}内容','official':False})
        self.assertFalse(tpl_form.is_valid())
        bad_tpl=m.CertificateTemplate.objects.create(name='历史空括号模板',body='内容{}测试')
        issue_resp=self.client.post('/certificates/issue/',{'template':bad_tpl.pk,'person':m.Person.objects.first().pk,'purpose':'测试','action':'preview'})
        self.assertContains(issue_resp,'模板含不支持的变量')
    def test_hazard_whitespace_project_dates_and_deleted_unique_code(self):
        from .services import transition_hazard
        h=m.Hazard.objects.first()
        with self.assertRaises(ValidationError):transition_hazard(h.pk,self.user,'assign','',responsible='   ')
        proj_form=model_form('projects',{'name':'日期错误项目','category':'工程','funds':'1000','starts':'2026-12-10','ends':'2026-12-01','responsible':'张三','progress':'0'})
        self.assertFalse(proj_form.is_valid())
        self.assertIn('ends',proj_form.errors)
        asset=m.Asset.objects.filter(code='ZC-002').first()
        soft_delete(asset,self.user,'报废清理')
        dup_form=model_form('assets',{'code':'ZC-002','name':'重复编号','category':'房屋','location':'测试','value':'100','status':'自用','status_since':'2026-12-01','responsible':'张三'})
        self.assertFalse(dup_form.is_valid())
        self.assertIn('已作废记录',str(dup_form.errors))
    def test_pdf_csp_and_backup_cleanup(self):
        from unittest.mock import patch
        from .files import upload_attachment
        from .forms import UploadForm
        from .backup import _create_local_backup
        p=m.Person.objects.first()
        pdf=SimpleUploadedFile('doc.pdf',b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF',content_type='application/pdf')
        uf=UploadForm({'category':'证件档案','caption':'PDF'},{'file':pdf});self.assertTrue(uf.is_valid())
        att=upload_attachment(uf,p,self.user)
        inline=self.client.get(f'/attachments/{att.pk}/')
        self.assertIn("object-src 'self'",inline['Content-Security-Policy'])
        self.assertTrue(b''.join(inline.streaming_content).startswith(b'%PDF-'))
        dl=self.client.get(f'/attachments/{att.pk}/?download=1')
        self.assertIn("object-src 'none'",dl['Content-Security-Policy'])
        self.assertTrue(b''.join(dl.streaming_content).startswith(b'%PDF-'))
        before_zips=set(self.data.joinpath('backups').glob('village-*.zip'))
        class BrokenZip:
            def __init__(self,path,*args,**kwargs):self.path=Path(path);self.path.write_bytes(b'partial')
            def __enter__(self):return self
            def __exit__(self,*args):return False
            def writestr(self,*args,**kwargs):raise OSError('模拟写入失败')
        if connection.vendor=='postgresql':
            with patch('village.backup.pg_command',return_value=b'-- sql\n'), patch('village.backup.zipfile.ZipFile',BrokenZip):
                with self.assertRaises(OSError):_create_local_backup(self.user)
        else:
            with patch('village.backup.sqlite3.connect',side_effect=OSError('模拟写入失败')):
                with self.assertRaises(OSError):_create_local_backup(self.user)
        self.assertFalse((self.data/'maintenance.lock').exists())
        self.assertEqual(list(self.data.joinpath('backups').glob('*.tmp')),[])
        self.assertEqual(set(self.data.joinpath('backups').glob('village-*.zip')),before_zips)

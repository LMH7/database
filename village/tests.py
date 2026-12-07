import uuid
import tempfile
from io import BytesIO
from datetime import date,timedelta
from pathlib import Path
from unittest import skipUnless
from django.test import TestCase,Client,override_settings
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from django.db import transaction,connection,IntegrityError
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from PIL import Image
from . import models as m
from .registry import MODULES,READ_ONLY
from .forms import model_form,UploadForm
from .services import (create_household,persist,restore_version,soft_delete,generate_tasks,
                       approve_verification,transition_hazard,Conflict,snapshot)
from .validators import make_identity,identity
from .importing import workbook_bytes,HEADERS,import_people,compare_insurance
from .analytics import dashboard_data

class PlatformTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.settings_override=override_settings(MEDIA_ROOT=Path(cls.temp.name)/'media',BACKUP_ROOT=Path(cls.temp.name)/'backups')
        cls.settings_override.enable();super().setUpClass()
    @classmethod
    def tearDownClass(cls):super().tearDownClass();cls.settings_override.disable();cls.temp.cleanup()
    @classmethod
    def setUpTestData(cls):
        call_command('seed_demo',password='VillageDemo2026!',verbosity=0)
        m.User.objects.update(must_change_password=False)
        cls.user=m.User.objects.get(username='cadre');cls.boss=m.User.objects.get(username='secretary')
    def setUp(self):self.client.force_login(self.user)
    def payload(self,key,obj):
        form=model_form(key,instance=obj);return {name:field.value() for name,field in form._bound_items()}
    def new_household(self,fail=False):
        return create_household({'grid':m.Grid.objects.first(),'group':m.VillagerGroup.objects.first(),'drum':'仁','address':'测试地址'},
            {'name':'事务测试','sex':'M','identity':make_identity(720,date(1971,2,3)),'birth_date':date(1971,2,3)},self.user,uuid.uuid4(),fail)
    def test_pages_all_modules(self):
        for key,config in MODULES.items():
            with self.subTest(key=key):
                self.assertEqual(self.client.get(reverse('list',args=[key])).status_code,200)
                obj=config.model.objects.first()
                if obj:self.assertEqual(self.client.get(reverse('detail',args=[key,obj.pk])).status_code,200)
                if key not in READ_ONLY:self.assertIn(self.client.get(reverse('new',args=[key])).status_code,[200,302])
        for url in ['/','/statistics/','/organization/','/imports/','/certificates/issue/','/audit/','/backups/']:
            self.assertEqual(self.client.get(url).status_code,200,url)
    def test_login_required_for_files_and_map(self):
        self.client.logout()
        for url in ['/','/backups/','/attachments/1/','/records/people/export/']:
            self.assertEqual(self.client.get(url).status_code,302)
    def test_csrf_required(self):
        client=Client(enforce_csrf_checks=True);client.force_login(self.user)
        self.assertEqual(client.post('/tasks/generate/').status_code,403)
    def test_first_login_enforced(self):
        self.user.must_change_password=True;self.user.save()
        self.assertRedirects(self.client.get('/'),'/password/',fetch_redirect_response=False)
        response=self.client.post('/password/',{'old_password':'VillageDemo2026!','new_password1':'NewOffice2026!','new_password2':'NewOffice2026!'})
        self.assertEqual(response.status_code,302);self.user.refresh_from_db();self.assertFalse(self.user.must_change_password)
    def test_same_business_access_both_roles(self):
        for u in [self.user,self.boss]:
            self.client.force_login(u)
            self.assertEqual(self.client.get('/records/people/export/').status_code,200)
            self.assertEqual(self.client.get('/audit/').status_code,200)
        self.client.force_login(self.user);self.assertEqual(self.client.get('/accounts/').status_code,403)
        self.client.force_login(self.boss);self.assertEqual(self.client.get('/accounts/').status_code,200)
    def test_account_create_forces_admin_and_first_password(self):
        self.client.force_login(self.boss)
        self.client.post('/accounts/',{'username':'newcadre','display_name':'测试干部','position':'网格员','password':'NewCadre2026!','role':'super'})
        u=m.User.objects.get(username='newcadre');self.assertEqual(u.role,'admin');self.assertTrue(u.must_change_password)
        self.client.post('/accounts/',{'action':'disable','user_id':u.pk});u.refresh_from_db();self.assertFalse(u.is_active)
        self.client.post('/accounts/',{'action':'reset','user_id':u.pk,'new_password':'ResetCadre2026!'});u.refresh_from_db();self.assertTrue(u.check_password('ResetCadre2026!'))
    def test_transaction_rolls_back_house_without_head(self):
        before=(m.Household.objects.count(),m.Person.objects.count())
        with self.assertRaises(ValidationError):self.new_household(fail=True)
        self.assertEqual(before,(m.Household.objects.count(),m.Person.objects.count()))
        h=self.new_household();self.assertEqual(h.head.household_id,h.pk)
    def test_household_idempotent(self):
        token=uuid.uuid4();data={'grid':m.Grid.objects.first(),'group':m.VillagerGroup.objects.first(),'drum':'仁','address':'测试'}
        p={'name':'防重复','sex':'M','identity':make_identity(721,date(1971,2,3)),'birth_date':date(1971,2,3)}
        a=create_household(data,p,self.user,token);b=create_household(data,p,self.user,token);self.assertEqual(a.pk,b.pk)
    def test_invalid_identity_and_phone_rejected(self):
        with self.assertRaises(ValidationError):identity('522631198001010001')
        p=m.Person.objects.first();data=self.payload('people',p);data['phone']='123';form=model_form('people',data,instance=p);self.assertFalse(form.is_valid())
    def test_population_change_pending_without_welfare_exit(self):
        case=m.WelfareCase.objects.first();p=case.person
        # A head cannot be cancelled until another valid member takes over.
        h=p.household;hd=self.payload('households',h);hd['head']=h.members.exclude(pk=p.pk).first().pk
        hf=model_form('households',hd,instance=h);self.assertTrue(hf.is_valid(),hf.errors);persist(hf,self.user,h.version);p.refresh_from_db()
        data=self.payload('people',p);data.update(status='death',change_reason='测试死亡核验',change_date=str(timezone.localdate()))
        form=model_form('people',data,instance=p);self.assertTrue(form.is_valid(),form.errors)
        persist(form,self.user,p.version);case.refresh_from_db();self.assertEqual(case.status,'active')
        self.assertTrue(m.PendingReview.objects.filter(person=p,module='welfare',resolved=False).exists())
        self.assertTrue(m.PopulationEvent.objects.filter(person=p,kind='death').exists())
    def test_version_conflict(self):
        a=m.Asset.objects.first();old_version=a.version;data=self.payload('assets',a);data['notes']='首次修改';form=model_form('assets',data,instance=a);self.assertTrue(form.is_valid());persist(form,self.user,old_version)
        fresh=m.Asset.objects.get(pk=a.pk);data=self.payload('assets',fresh);form=model_form('assets',data,instance=fresh);self.assertTrue(form.is_valid())
        with self.assertRaises(Conflict):persist(form,self.user,old_version)
    def test_history_restore_and_soft_delete(self):
        p=m.Person.objects.filter(relation='子女').first();before=p.name;data=self.payload('people',p);data['name']='已改名'
        form=model_form('people',data,instance=p);self.assertTrue(form.is_valid(),form.errors);persist(form,self.user,p.version)
        log=m.Audit.objects.filter(model='person',object_id=p.pk,action='修改').first();restore_version(m.Person,p.pk,self.user,log.pk);p.refresh_from_db();self.assertEqual(p.name,before)
        soft_delete(p,self.user,'误删演示');self.assertFalse(m.Person.objects.filter(pk=p.pk).exists());self.assertTrue(m.Person.all_objects.filter(pk=p.pk).exists())
        restore_version(m.Person,p.pk,self.user);self.assertTrue(m.Person.objects.filter(pk=p.pk).exists())
    def test_cannot_remove_active_head(self):
        p=m.Household.objects.first().head
        with self.assertRaises(ValidationError):soft_delete(p,self.user,'测试')
    def test_household_soft_delete_and_consistent_recovery(self):
        h=m.Household.objects.first();ids=list(h.members.values_list('pk',flat=True))
        soft_delete(h,self.user,'整户误删测试')
        self.assertFalse(m.Household.objects.filter(pk=h.pk).exists())
        self.assertEqual(m.Person.objects.filter(pk__in=ids).count(),0)
        restored=restore_version(m.Household,h.pk,self.user)
        self.assertEqual(m.Person.objects.filter(pk__in=ids).count(),len(ids))
        self.assertEqual(restored.head.household_id,h.pk)
    def test_tasks_idempotent(self):
        generate_tasks();count=m.Task.objects.count();generate_tasks();self.assertEqual(count,m.Task.objects.count())
    def test_receipt_and_ledger_atomic(self):
        due=m.RentDue.objects.first();data={'due':due.pk,'date':str(timezone.localdate()),'amount':'100','notes':'追加测试'}
        form=model_form('receipts',data);self.assertTrue(form.is_valid(),form.errors);r=persist(form,self.user)
        ledger=m.CashEntry.objects.get(receipt=r);self.assertEqual(ledger.amount,r.amount)
        soft_delete(r,self.user,'收款误登');self.assertFalse(m.CashEntry.objects.filter(pk=ledger.pk).exists())
        restore_version(m.Receipt,r.pk,self.user);self.assertTrue(m.CashEntry.objects.filter(pk=ledger.pk).exists())
        form=model_form('receipts',{**data,'amount':'99999999'});self.assertTrue(form.is_valid())
        count=m.Receipt.objects.count()
        with self.assertRaises(ValidationError):persist(form,self.user)
        self.assertEqual(count,m.Receipt.objects.count())
    def test_hazard_closed_requires_photo(self):
        h=m.Hazard.objects.first()
        transition_hazard(h.pk,self.user,'assign','',responsible='测试责任人')
        with self.assertRaises(ValidationError):transition_hazard(h.pk,self.user,'rectify','整改完成')
        image=Image.new('RGB',(10,10),'green');out=BytesIO();image.save(out,'PNG')
        upload=SimpleUploadedFile('after.png',out.getvalue(),content_type='image/png')
        form=UploadForm({'category':'整改后照片','caption':'测试'},{'file':upload});self.assertTrue(form.is_valid())
        from .files import upload_attachment
        upload_attachment(form,h,self.user)
        transition_hazard(h.pk,self.user,'rectify','已清理');transition_hazard(h.pk,self.user,'close','复查合格')
        h.refresh_from_db();self.assertEqual(h.status,'closed');self.assertEqual(h.reviewer,self.user)
    def test_verification_exit_is_only_suggestion(self):
        case=m.WelfareCase.objects.first();v=m.WelfareVerification.objects.create(case=case,date=timezone.localdate(),conclusion='exit',submitter=self.user)
        approve_verification(v.pk,self.user);case.refresh_from_db();self.assertEqual(case.status,'exit_suggested');self.assertTrue(case.person.tags.filter(pk=case.tag_id).exists())
        with self.assertRaises(ValidationError):approve_verification(v.pk,self.user)
    def test_excel_per_household_partial_success_and_repeat(self):
        base=['TEST-NEW','01','示例第1村民组','仁','导入测试地址']
        valid=base+['导入户主','男',make_identity(911,date(1979,2,4)),'1979-02-04','户主','','']
        bad=['TEST-BAD','01','示例第1村民组','仁','错误地址','错误人员','男','123','1979-02-04','户主','','']
        payload=workbook_bytes(HEADERS,[valid,bad]);batch=import_people(SimpleUploadedFile('people.xlsx',payload),self.user)
        self.assertEqual([r['结果'] for r in batch.results],['成功','失败']);self.assertFalse(m.Household.objects.filter(code='TEST-BAD').exists())
        batch=import_people(SimpleUploadedFile('people.xlsx',payload),self.user);self.assertEqual(batch.results[0]['结果'],'跳过')
    def test_external_insurance_unmatched_and_no_overwrite(self):
        ins=m.Insurance.objects.first();before=ins.status
        external=make_identity(930,date(1979,2,4));payload=workbook_bytes(['身份证号'],[[ins.person.identity],[external]])
        batch=compare_insurance(SimpleUploadedFile('ins.xlsx',payload),ins.year,self.user)
        self.assertTrue(any(r['说明']=='未匹配有效档案或档案已注销' for r in batch.results));ins.refresh_from_db();self.assertEqual(ins.status,before)
    def test_export_full_identity_formula_literal(self):
        response=self.client.get('/records/people/export/');wb=load_workbook(BytesIO(response.content))
        headers=[c.value for c in wb.active[1]];self.assertIn('身份证号',headers);self.assertIn('银行账号（业务需要时填写）',headers)
        payload=workbook_bytes(['说明'],[['=HYPERLINK("bad")']]);wb=load_workbook(BytesIO(payload));self.assertEqual(wb.active['A2'].data_type,'s')
    def test_certificate_snapshot_and_duplicate_confirm(self):
        t=m.CertificateTemplate.objects.first();p=m.Person.objects.first();token=uuid.uuid4();data={'template':t.pk,'person':p.pk,'purpose':'测试用途','recipient':'测试单位','action':'confirm','token':str(token)}
        a=self.client.post('/certificates/issue/',data);self.assertEqual(a.status_code,302)
        cert=m.Certificate.objects.get(person=p);original=cert.body_snapshot
        self.client.post('/certificates/issue/',data);self.assertEqual(m.Certificate.objects.filter(person=p).count(),1)
        p.name='新姓名';p.save();t.body='变更模板';t.save()
        cert.refresh_from_db();self.assertEqual(cert.body_snapshot,original);self.assertContains(self.client.get(f'/certificates/{cert.pk}/print/'),'测试用途')
    def test_unsafe_template_not_executed(self):
        form=model_form('templates',{'name':'坏模板','body':'{name.__class__}','official':False});self.assertFalse(form.is_valid())
    def test_no_external_asset_urls(self):
        from django.conf import settings
        for file in (settings.BASE_DIR/'static').glob('*'):
            if file.suffix not in ['.js','.css']:continue
            text=file.read_text(encoding='utf-8');self.assertNotIn('https://',text);self.assertNotIn('http://',text)
        response=self.client.get('/');self.assertIn("connect-src 'self'",response['Content-Security-Policy'])
    def test_exact_age_partition(self):
        stats=dashboard_data()['population'];self.assertEqual(stats['total'],stats['child']+stats['adult']+stats['senior']);self.assertEqual(stats['total'],stats['male']+stats['female'])
    @skipUnless(connection.vendor=='postgresql','PostgreSQL database constraints')
    def test_database_invalid_identity_rejected(self):
        p=m.Person.objects.first()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():m.Person.objects.filter(pk=p.pk).update(identity='123')
    @skipUnless(connection.vendor=='postgresql','PostgreSQL database constraints')
    def test_database_household_without_head_deferred_rejected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                m.Household.objects.create(code='INVALID-HOUSE',grid=m.Grid.objects.first(),group=m.VillagerGroup.objects.first(),drum='仁',address='测试')
                with connection.cursor() as cursor:cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
    @skipUnless(connection.vendor=='postgresql','PostgreSQL audit and history protection')
    def test_database_audit_and_physical_delete_protected(self):
        log=m.Audit.objects.first()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():m.Audit.objects.filter(pk=log.pk).update(reason='篡改')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cur:cur.execute('DELETE FROM village_person WHERE id=%s',[m.Person.objects.filter(relation='子女').first().pk])

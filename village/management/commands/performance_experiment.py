import json
from pathlib import Path
from django.core.management.base import BaseCommand,CommandError
from django.db import connection
from village import models as m

class Command(BaseCommand):
    help='真实执行EXPLAIN ANALYZE，比较业务类别+日期联合索引前后；记录结果一致性。'
    def add_arguments(self,p):p.add_argument('--output',default='docs/performance-result.json')
    def handle(self,*args,**opts):
        if connection.vendor!='postgresql':raise CommandError('本实验要求PostgreSQL。')
        query="SELECT id,person_id,date FROM village_business WHERE category=%s AND date>=%s AND date<%s AND deleted_at IS NULL ORDER BY date"
        params=['重点人员走访','2026-01-01','2026-04-01']
        with connection.cursor() as cur:
            cur.execute('ANALYZE village_business')
            cur.execute('DROP INDEX IF EXISTS experiment_business_category_date')
            cur.execute(query,params);before_rows=cur.fetchall()
            baseline=[]
            for _ in range(5):
                cur.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+query,params);baseline.append(cur.fetchone()[0][0])
            cur.execute('CREATE INDEX experiment_business_category_date ON village_business(category,date) WHERE deleted_at IS NULL')
            cur.execute('ANALYZE village_business');cur.execute(query,params);after_rows=cur.fetchall()
            optimized=[]
            for _ in range(5):
                cur.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+query,params);optimized.append(cur.fetchone()[0][0])
            cur.execute('SELECT version()');version=cur.fetchone()[0]
        assert sorted(before_rows)==sorted(after_rows)
        import statistics
        b=statistics.median(x['Execution Time'] for x in baseline);a=statistics.median(x['Execution Time'] for x in optimized)
        result={'database':version,'dataset':{'households':m.Household.objects.count(),'people':m.Person.objects.count(),'business_records':m.Business.objects.count(),'attachments':m.Attachment.objects.count()},
            'query':query,'parameters':params,'index':'CREATE INDEX experiment_business_category_date ON village_business(category,date) WHERE deleted_at IS NULL',
            'repeat_count':5,'measurement':'EXPLAIN ANALYZE actual execution time in milliseconds, median of 5; local machine only',
            'before_median_ms':b,'after_median_ms':a,'speedup':b/a if a else None,'results_identical':True,'result_rows':len(before_rows),'before_plans':baseline,'after_plans':optimized}
        path=Path(opts['output']);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        self.stdout.write(f'真实实验：{b:.3f}ms → {a:.3f}ms；结果一致，{len(before_rows)}行。记录：{path}')

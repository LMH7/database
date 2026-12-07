from datetime import date
from django.db.models import Count,Sum,Q
from django.db.models.functions import ExtractYear, ExtractMonth
from django.utils import timezone
from . import models as m
from .choices import PARTY_POLITICAL
from .services import visible_records

def age_cutoff(today,years):
    try:return today.replace(year=today.year-years)
    except ValueError:return date(today.year-years,2,28)

def dashboard_data():
    today=timezone.localdate();people=m.Person.objects.filter(status='normal')
    adult=age_cutoff(today,18);senior=age_cutoff(today,60)
    population=people.aggregate(total=Count('id'),male=Count('id',filter=Q(sex='M')),female=Count('id',filter=Q(sex='F')),
                               child=Count('id',filter=Q(birth_date__gt=adult)),adult=Count('id',filter=Q(birth_date__lte=adult,birth_date__gt=senior)),senior=Count('id',filter=Q(birth_date__lte=senior)))
    population['child_pct']=population['child']/population['total']*100 if population['total'] else 0
    population['adult_end_pct']=(population['child']+population['adult'])/population['total']*100 if population['total'] else 0
    gridrows=[]
    for g in m.Grid.objects.all().order_by('code'):
        qs=people.filter(household__grid=g)
        gridrows.append({'name':str(g),'households':m.Household.objects.filter(grid=g).count(),'people':qs.count(),'key':qs.filter(tags__welfare=True,tags__deleted_at__isnull=True).distinct().count()})
    cash=m.CashEntry.objects.aggregate(income=Sum('amount',filter=Q(direction='in')),expense=Sum('amount',filter=Q(direction='out')))
    fire=[]
    first=today.replace(day=1)
    for grid in m.Grid.objects.all().order_by('code'):
        tasks=visible_records(m.Task).filter(grid=grid,kind='fire',period__gte=first,period__lte=today)
        due=tasks.count();completed=tasks.filter(completed=True).count()
        hazards=m.Hazard.objects.filter(inspection__deleted_at__isnull=True,inspection__site__deleted_at__isnull=True,inspection__site__grid=grid,inspection__site__kind='fire')
        total=hazards.count();closed=hazards.filter(status='closed').count()
        sites=m.Site.objects.filter(grid=grid,kind='fire')
        visited=m.Inspection.objects.filter(site__in=sites,date__gte=first,date__lte=today).values('site_id').distinct().count()
        if due or total or sites.exists():fire.append({'grid':str(grid),'due':due,'done':completed,'rate':round(completed/due*100,1) if due else 0,'coverage':f'{visited}/{sites.count()}','hazards':total,'closed':closed,'close_rate':round(closed/total*100,1) if total else 0})
    events=list(visible_records(m.PopulationEvent).filter(date__year=today.year).values('kind').annotate(total=Count('id')))
    for row in events:row['kind']=dict(m.PopulationEvent._meta.get_field('kind').choices).get(row['kind'],row['kind'])
    insurance_stats=list(visible_records(m.Insurance).filter(year=today.year).values('status').annotate(total=Count('id')))
    for row in insurance_stats:row['status']=dict(m.Insurance._meta.get_field('status').choices).get(row['status'],row['status'])
    cash_months=list(m.CashEntry.objects.filter(date__year=today.year).annotate(month=ExtractMonth('date')).values('month','direction').annotate(total=Sum('amount')).order_by('month'))
    for row in cash_months:row['direction']={'in':'收入','out':'支出'}[row['direction']]
    return {'population':population,'household_count':m.Household.objects.count(),'party_count':visible_records(m.PartyProfile).count(),
        'pending_count':visible_records(m.PendingReview).filter(resolved=False).count(),'grid_rows':gridrows,'cash':cash,'fire_rows':fire,
        'events':events,
        'welfare_stats':list(visible_records(m.WelfareCase).filter(status__in=['active','exit_suggested'],person__status='normal').values('tag__name','cause').annotate(people=Count('person',distinct=True),households=Count('person__household',distinct=True))),
        'insurance_stats':insurance_stats,
        'pledge_stats':list(visible_records(m.Pledge).values('status').annotate(total=Count('id'))),
        'cash_months':cash_months,
        'attachment_months':list(m.Attachment.objects.annotate(year=ExtractYear('created_at'),month=ExtractMonth('created_at')).values('year','month','category').annotate(total=Count('id')).order_by('-year','-month')[:24])}

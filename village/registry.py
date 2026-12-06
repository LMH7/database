from dataclasses import dataclass
from . import models as m

@dataclass
class Module:
    model: type
    title: str
    section: str
    columns: tuple
    search: tuple
    filters: tuple = ()
    fields: tuple = ()

MODULES = {}
def reg(key, model, title, section, cols, search, filters='', fields=''):
    MODULES[key] = Module(model,title,section,tuple(cols.split()),tuple(search.split()),tuple(filters.split()),tuple(fields.split()))

reg('households',m.Household,'家庭户档案','村民档案','code head grid group drum population','code head__name address','grid group drum allowance poverty special disabled veteran', 'grid group drum address contact poverty allowance special disabled veteran head')
reg('people',m.Person,'村民个人档案','村民档案','name sex age identity household display_tags status','name identity household__code residence','household__grid household__group household__drum tags status sex','name sex identity birth_date ethnicity household relation political education marital health disability_type disability_level tags phone registered_address residence bank_account status change_date change_reason')
reg('events',m.PopulationEvent,'人口变动记录','村民档案','person kind date description','person__name description','kind','person kind date description')
reg('reviews',m.PendingReview,'人员变动待核验','村民档案','person module resolved reason reviewer','person__name reason','module resolved')
reg('party',m.PartyProfile,'党员名册','党务管理','person branch category work_status party_age','person__name person__identity','branch category work_status','person joined confirmed branch title category work_status skills')
reg('assignments',m.PartyAssignment,'党员网格联户','党务管理','profile grid role coverage','profile__person__name coverage','grid','profile grid role coverage')
reg('pledges',m.Pledge,'承诺践诺台账','党务管理','profile year content status completed_date','profile__person__name content','year status','profile year content date status completed_date')
reg('activities',m.PartyActivity,'组织生活','党务管理','name branch date','name notes','branch','branch date name people notes')
reg('party-dues',m.PartyDues,'党费记录','党务管理','profile period amount date','profile__person__name period','','profile date amount period')
reg('assets',m.Asset,'集体资产','集体三资','code name category value status responsible','code name location','category status','code name category location value status status_since responsible notes')
reg('resources',m.Resource,'集体资源','集体三资','code name category quantity usage tenant','code name tenant','category usage','code name category quantity unit ownership usage tenant person household')
reg('contracts',m.Contract,'合同与收益','集体三资','code tenant starts ends annual_amount next_due status','code tenant','status','code asset resource tenant starts ends annual_amount payment_method next_due status')
reg('rent-dues',m.RentDue,'租金应收期次','集体三资','contract due_date amount paid','contract__code','','contract due_date amount')
reg('receipts',m.Receipt,'收款登记','集体三资','due date amount notes','due__contract__code notes','','due date amount notes')
reg('cash',m.CashEntry,'资金收支流水','集体三资','date summary direction amount category handler','summary contract__code','direction category','date summary direction amount category contract asset handler')
reg('sites',m.Site,'监管对象与消防点位','安全巡查','name kind category grid responsible frequency','name address responsible','kind grid core_area','kind name category address grid responsible phone core_area person frequency task_start')
reg('inspections',m.Inspection,'检查与巡查记录','安全巡查','site date result description','site__name description','site__kind site__grid result','site date inspectors result description requirements deadline')
reg('hazards',m.Hazard,'隐患整改闭环','安全巡查','inspection description responsible deadline status','description responsible inspection__site__name','status inspection__site__kind')
reg('tasks',m.Task,'周期任务','安全巡查','label grid period deadline completed','label','kind grid completed')
reg('welfare',m.WelfareCase,'民政保障台账','民政医保','person tag cause status monthly_amount last_verified','person__name person__identity','tag status person__household__grid cause','person tag enrolled supported_count monthly_amount cause measures status')
reg('verifications',m.WelfareVerification,'动态核验与审核','民政医保','case date conclusion status submitter reviewer','case__person__name notes','status conclusion','case date population_change income_change expense_change veto conclusion notes')
reg('insurance',m.Insurance,'年度医保台账','民政医保','person year status kind payment_status amount','person__name person__identity reason','year status person__household__grid kind','person year status kind payment_status subsidy amount paid_date source reason')
reg('contacts',m.Contact,'征缴联系记录','民政医保','insurance date method notes promised','insurance__person__name notes','method','insurance date method notes promised')
reg('templates',m.CertificateTemplate,'证明模板','证明办理','name revision official','name body','official','name body official')
reg('certificates',m.Certificate,'证明开具记录','证明办理','serial person title_snapshot issuer created_at','serial person__name purpose','','')
reg('projects',m.Project,'项目管理','课程补充','name category funds responsible progress','name category','category','name category funds starts ends responsible progress people')
reg('business',m.Business,'日常业务与自建栏目','课程补充','person category date handler description','person__name category description','category','person category date description handler')
reg('buildings',m.Building,'房屋与户关联','基础配置','code name verified height','code name','verified','code name x y height households verified')
reg('hamlets',m.Hamlet,'自然寨','基础配置','name','name','','name')
reg('groups',m.VillagerGroup,'村民组','基础配置','name hamlet','name','hamlet','name hamlet')
reg('grids',m.Grid,'基础网格','基础配置','code name branch','code name','branch','code name branch')
reg('branches',m.Branch,'党支部','基础配置','name','name','','name')
reg('tags',m.Tag,'民生标签与核验周期','基础配置','name welfare interval','name','welfare','name welfare interval')
reg('checklists',m.ChecklistItem,'巡查检查清单','基础配置','kind text','text','kind','kind text')
reg('attachments',m.Attachment,'附件与图片台账','资料审计','original_name category caption uploader created_at','original_name category caption','category')

READ_ONLY = {'events','reviews','hazards','tasks','certificates','attachments'}
MODEL_KEYS = {v.model._meta.model_name:k for k,v in MODULES.items()}

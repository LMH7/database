def navigation(request):
    from .registry import MODULES
    sections={}
    for key,m in MODULES.items(): sections.setdefault(m.section,[]).append((key,m.title))
    return {'navigation':sections, 'app_name':'肇兴村务', 'demo_mode': __import__('os').getenv('DEMO_MODE','1')=='1'}

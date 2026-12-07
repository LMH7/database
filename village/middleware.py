from urllib.parse import quote
from django.shortcuts import redirect
from django.conf import settings
from django.http import HttpResponse

class AccessMiddleware:
    def __init__(self,get_response): self.get_response=get_response
    def __call__(self,request):
        from django.utils.translation import activate
        activate('zh-hans')
        if (settings.DATA_DIR/'maintenance.lock').exists() and request.path!='/health/':
            return HttpResponse('正在备份或恢复维护，请稍后再试。',status=503)
        public=request.path in ['/login/','/health/'] or request.path.startswith('/static/')
        if not public:
            if not request.user.is_authenticated: return redirect('/login/?next='+quote(request.get_full_path()))
            if request.user.must_change_password and request.path not in ['/password/','/logout/']:
                return redirect('/password/')
        response=self.get_response(request)
        response.setdefault('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
        if not public: response['Cache-Control']='no-store'
        return response

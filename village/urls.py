from django.urls import path
from . import views as v

urlpatterns=[path('',v.dashboard,name='dashboard'),path('health/',v.health),path('login/',v.login_view,name='login'),path('logout/',v.logout_view,name='logout'),
    path('password/',v.password_view,name='password'),path('households/new/',v.new_household,name='new_household'),
    path('records/<slug:key>/',v.record_list,name='list'),path('records/<slug:key>/new/',v.record_form,name='new'),
    path('records/<slug:key>/export/',v.export,name='export'),path('records/<slug:key>/<int:pk>/',v.detail,name='detail'),
    path('records/<slug:key>/<int:pk>/edit/',v.record_form,name='edit'),path('records/<slug:key>/<int:pk>/action/<slug:action>/',v.mutate,name='mutate'),
    path('records/<slug:key>/<int:pk>/delete/',v.delete_record,name='delete_record'),
    path('records/<slug:key>/<int:pk>/upload/',v.attachment_upload,name='upload'),path('attachments/<int:pk>/',v.attachment_download,name='attachment'),
    path('hazards/<int:pk>/action/',v.hazard_action,name='hazard_action'),path('verifications/<int:pk>/action/',v.verification_action,name='verification_action'),
    path('reviews/<int:pk>/resolve/',v.resolve_review,name='resolve_review'),path('imports/',v.import_view,name='imports'),
    path('imports/template/<slug:kind>/',v.import_template,name='import_template'),path('imports/<int:pk>/',v.import_result,name='import_result'),
    path('certificates/issue/',v.issue,name='issue'),path('certificates/<int:pk>/print/',v.print_certificate,name='print_certificate'),
    path('assets/<int:pk>/label/',v.asset_label,name='asset_label'),path('organization/',v.organization,name='organization'),
    path('accounts/',v.accounts,name='accounts'),path('audit/',v.audit_list,name='audit'),path('statistics/',v.statistics,name='statistics'),
    path('tasks/generate/',v.refresh_tasks,name='generate_tasks'),
    path('backups/',v.backup_center,name='backups'),path('backups/<str:name>/',v.backup_download,name='backup_download')]

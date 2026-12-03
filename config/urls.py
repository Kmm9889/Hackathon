from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from portaria.views_auth import CustomLoginView, cadastro_usuario, redirecionar_login_admin

handler403 = 'portaria.error_views.handler403'
handler404 = 'portaria.error_views.handler404'
handler500 = 'portaria.error_views.handler500'

urlpatterns = [
    path('admin/login/', redirecionar_login_admin, name='admin_login'),
    path('admin/', admin.site.urls),
    path('login/', CustomLoginView.as_view(), name='login'),
    path('cadastro/', cadastro_usuario, name='cadastro'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path(
        'recuperar-senha/',
        auth_views.PasswordResetView.as_view(template_name='registration/password_reset_form.html'),
        name='password_reset',
    ),
    path(
        'recuperar-senha/enviado/',
        auth_views.PasswordResetDoneView.as_view(template_name='registration/password_reset_done.html'),
        name='password_reset_done',
    ),
    path(
        'recuperar-senha/confirmar/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(template_name='registration/password_reset_confirm.html'),
        name='password_reset_confirm',
    ),
    path(
        'recuperar-senha/concluido/',
        auth_views.PasswordResetCompleteView.as_view(template_name='registration/password_reset_complete.html'),
        name='password_reset_complete',
    ),
    path('', include('portaria.urls')),
]

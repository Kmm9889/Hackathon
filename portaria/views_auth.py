from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.urls import reverse

from portaria.forms import CadastroUsuarioForm, EmailAuthenticationForm
from portaria.permissions import (
    obter_url_destino_usuario,
    usuario_eh_administrador,
    usuario_eh_porteiro,
)


class CustomLoginView(LoginView):
    template_name = 'registration/login.html'
    authentication_form = EmailAuthenticationForm

    def dispatch(self, request, *args, **kwargs):
        next_url = request.GET.get('next', '')
        if request.user.is_authenticated and next_url.startswith('/admin') and not request.user.is_staff:
            messages.warning(
                request,
                'Sua conta não possui acesso à Administração. Entre com um usuário administrativo ou volte ao seu painel.',
            )
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self):
        redirect_to = self.get_redirect_url()
        user = self.request.user
        if redirect_to:
            if redirect_to.startswith(('/admin', '/painel')) and not usuario_eh_administrador(user):
                return reverse(obter_url_destino_usuario(user))
            if redirect_to.startswith(('/portaria', '/historico')) and not usuario_eh_porteiro(user):
                return reverse(obter_url_destino_usuario(user))
            return redirect_to
        return reverse(obter_url_destino_usuario(user))


@login_required
def pos_login(request):
    return redirect(obter_url_destino_usuario(request.user))


def cadastro_usuario(request):
    if request.user.is_authenticated:
        return redirect(obter_url_destino_usuario(request.user))

    if request.method == 'POST':
        form = CadastroUsuarioForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user, backend='portaria.auth_backend.EmailInstitutionalBackend')
            messages.success(request, 'Cadastro realizado com sucesso! Bem-vindo ao IFNMG Face Access.')
            return redirect(obter_url_destino_usuario(user))
    else:
        form = CadastroUsuarioForm()

    return render(request, 'registration/cadastro.html', {'form': form})

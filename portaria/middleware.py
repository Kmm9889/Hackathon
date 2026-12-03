import logging

from django.contrib import messages
from django.contrib.messages.api import MessageFailure
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from portaria.permissions import obter_url_destino_usuario, usuario_eh_administrador
from portaria.services.auditoria import obter_ip_cliente

logger = logging.getLogger('portaria.security')

ADMIN_PREFIX = '/admin/'
ADMIN_ALLOWLIST = {
    '/admin/login',
    '/admin/login/',
    '/admin/logout',
    '/admin/logout/',
}


def _eh_requisicao_api_ou_webhook(request) -> bool:
    path = request.path_info
    return path.startswith('/api/') or path.startswith('/webhook/')


def _registrar_tentativa_negada(request, detalhe=''):
    user = getattr(request, 'user', None)
    logger.warning(
        'Acesso negado (LGPD): user_id=%s email=%s metodo=%s path=%s ip=%s detalhe=%s',
        getattr(user, 'pk', None),
        getattr(user, 'email', ''),
        request.method,
        request.get_full_path(),
        obter_ip_cliente(request),
        detalhe or 'sem detalhe',
    )


def _adicionar_aviso(request, texto: str):
    try:
        messages.warning(request, texto)
    except MessageFailure:
        # Fallback defensivo caso o storage de mensagens não esteja disponível.
        logger.debug('Não foi possível adicionar mensagem de acesso negado.')


def _resposta_acesso_negado_web(request, detalhe=''):
    """Redireciona para a tela inicial do perfil, ou mostra 403 se houver risco de loop."""
    _registrar_tentativa_negada(request, detalhe)

    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        login_url = reverse('login')
        if request.path != login_url:
            _adicionar_aviso(request, 'Você não tem acesso a essa área. Faça login para continuar.')
            return redirect(f'{login_url}?next={request.get_full_path()}')
        resp = render(request, 'errors/403.html', status=403)
        resp._access_denied_fallback = True
        return resp

    destino_name = obter_url_destino_usuario(user)
    destino_url = reverse(destino_name)
    caminho_atual = request.path

    if caminho_atual == destino_url or caminho_atual.rstrip('/') == destino_url.rstrip('/'):
        resp = render(request, 'errors/403.html', status=403)
        resp._access_denied_fallback = True
        return resp

    _adicionar_aviso(request, 'Você não tem acesso a essa área.')
    return redirect(destino_url)


class AdminAccessMiddleware:
    """Exige o perfil de Administração em todas as páginas e ações do Django Admin."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if path.startswith(ADMIN_PREFIX) and path not in ADMIN_ALLOWLIST:
            user = getattr(request, 'user', None)
            if (
                user is not None
                and user.is_authenticated
                and not usuario_eh_administrador(user)
            ):
                raise PermissionDenied('Acesso restrito à administração.')
        return self.get_response(request)


class APIErrorMiddleware:
    """Respostas JSON simples para erros de API, mantendo o detalhe nos logs."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        """Chamado pelo Django para exceções levantadas pela view."""
        if not _eh_requisicao_api_ou_webhook(request):
            return None

        if isinstance(exception, PermissionDenied):
            _registrar_tentativa_negada(request, exception)
            return JsonResponse({'ok': False, 'erro': 'Acesso negado.'}, status=403)

        if isinstance(exception, Http404):
            return JsonResponse(
                {'ok': False, 'erro': 'Recurso não encontrado.'},
                status=404,
            )

        logger.error(
            'Erro interno na API: metodo=%s path=%s user=%s ip=%s',
            request.method,
            request.path_info,
            getattr(getattr(request, 'user', None), 'pk', None),
            obter_ip_cliente(request),
            exc_info=exception,
        )
        return JsonResponse(
            {'ok': False, 'erro': 'Erro interno. Tente novamente.'},
            status=500,
        )


class AccessDeniedRedirectMiddleware:
    """Converte 403 web em redirecionamento para a tela inicial do perfil, com aviso."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            response = self.get_response(request)
        except PermissionDenied as exc:
            if _eh_requisicao_api_ou_webhook(request):
                raise
            return _resposta_acesso_negado_web(request, exc)

        if response.status_code == 403 and not _eh_requisicao_api_ou_webhook(request):
            # Não redireciona se já for a nossa página 403 de fallback anti-loop.
            if not getattr(response, '_access_denied_fallback', False):
                return _resposta_acesso_negado_web(request, 'resposta 403')
        return response

    def process_exception(self, request, exception):
        if not isinstance(exception, PermissionDenied):
            return None
        if _eh_requisicao_api_ou_webhook(request):
            return None
        return _resposta_acesso_negado_web(request, exception)

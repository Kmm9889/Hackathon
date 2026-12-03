import logging

from django.shortcuts import render

from portaria.middleware import _resposta_acesso_negado_web
from portaria.services.auditoria import obter_ip_cliente

logger = logging.getLogger('portaria.security')


def _usuario_id(request):
    return getattr(getattr(request, 'user', None), 'pk', None)


def handler403(request, exception=None):
    return _resposta_acesso_negado_web(request, exception or 'acesso negado')


def handler404(request, exception=None):
    logger.warning(
        'Erro 404: metodo=%s path=%s user=%s ip=%s detalhe=%s',
        request.method,
        request.path,
        _usuario_id(request),
        obter_ip_cliente(request),
        exception or 'sem detalhe',
    )
    return render(request, 'errors/404.html', status=404)


def handler500(request):
    logger.error(
        'Erro 500: metodo=%s path=%s user=%s ip=%s',
        request.method,
        request.path,
        _usuario_id(request),
        obter_ip_cliente(request),
    )
    return render(request, 'errors/500.html', status=500)

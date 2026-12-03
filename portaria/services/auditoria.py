from portaria.models import LogConsultaBiometrica


def obter_ip_cliente(request) -> str | None:
    if request is None:
        return None
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        return x_forwarded_for.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def registrar_log_biometrico(usuario, pessoa=None, acao: str = '', detalhes: str = '', request=None):
    """Registra auditoria LGPD de acesso ou consulta a dados biométricos."""
    user = usuario if getattr(usuario, 'is_authenticated', False) else None
    LogConsultaBiometrica.objects.create(
        usuario=user,
        pessoa=pessoa,
        acao=acao[:50],
        detalhes=(detalhes or '')[:255],
        ip_origem=obter_ip_cliente(request),
    )

from django.utils import timezone

from portaria.models import (
    Pessoa,
    RegistroAcesso,
    SentidoAcesso,
    SolicitacaoSaida,
    StatusSolicitacao,
)
from portaria.services.regras import expirar_solicitacoes_vencidas


def dashboard_callback(request, context):
    """Injeta os números do dia no painel inicial do Django Admin (Unfold)."""
    expirar_solicitacoes_vencidas()
    hoje = timezone.localdate()

    registros_hoje = RegistroAcesso.objects.filter(data_hora__date=hoje)
    context['kpis_dia'] = {
        'entradas_hoje': registros_hoje.filter(sentido=SentidoAcesso.ENTRADA).count(),
        'saidas_hoje': registros_hoje.filter(sentido=SentidoAcesso.SAIDA).count(),
        'atrasos_hoje': registros_hoje.filter(atraso=True).count(),
        'saidas_pendentes': SolicitacaoSaida.objects.filter(status=StatusSolicitacao.PENDENTE).count(),
        'pessoas_ativas': Pessoa.objects.filter(ativo=True).count(),
        'com_biometria': Pessoa.objects.filter(ativo=True, encoding_facial__isnull=False).count(),
    }
    return context

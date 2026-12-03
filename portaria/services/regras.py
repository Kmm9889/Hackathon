from datetime import datetime, timedelta

from django.utils import timezone

from portaria.models import (
    Pessoa,
    RegraAcesso,
    SentidoAcesso,
    SolicitacaoSaida,
    StatusSolicitacao,
    TipoPessoa,
)


def _somar_minutos(hora, minutos: int):
    base = datetime.combine(timezone.localdate(), hora)
    return (base + timedelta(minutes=minutos)).time()


def expirar_solicitacoes_vencidas(aluno: Pessoa | None = None):
    qs = SolicitacaoSaida.objects.filter(
        status=StatusSolicitacao.PENDENTE,
        data_hora_expiracao__lte=timezone.now(),
    )
    if aluno is not None:
        qs = qs.filter(aluno=aluno)
    qs.update(status=StatusSolicitacao.EXPIRADA, data_hora_resposta=timezone.now())


def obter_solicitacao_recente_aluno(aluno: Pessoa) -> SolicitacaoSaida | None:
    expirar_solicitacoes_vencidas(aluno=aluno)
    janela = timezone.now() - timedelta(hours=4)
    return (
        SolicitacaoSaida.objects.filter(
            aluno=aluno,
            data_hora_solicitacao__gte=janela,
        )
        .select_related('responsavel')
        .order_by('-data_hora_solicitacao')
        .first()
    )


def avaliar_horario_acesso(pessoa: Pessoa, sentido: str = SentidoAcesso.ENTRADA, momento=None) -> dict:
    """
    Avalia regras de acesso por turno/modalidade, atraso e necessidade de autorização de saída para menores.
    O porteiro sempre toma a decisão final, recebendo alertas claros da regra aplicada.
    """
    agora_local = timezone.localtime(momento or timezone.now())
    hora_atual = agora_local.time()

    resultado = {
        'autorizado': True,
        'atraso': False,
        'fora_do_horario': False,
        'requer_autorizacao_responsavel': False,
        'pode_liberar': True,
        'nivel_alerta': 'ok',  # ok | warning | danger
        'alertas': [],
        'regra': None,
        'solicitacao_saida': None,
    }

    if not pessoa.ativo:
        resultado['autorizado'] = False
        resultado['fora_do_horario'] = True
        resultado['pode_liberar'] = False
        resultado['nivel_alerta'] = 'danger'
        resultado['alertas'].append('Cadastro inativo no sistema. Acesso não autorizado.')
        return resultado

    regra = RegraAcesso.obter_regra(pessoa)
    resultado['regra'] = regra

    if regra:
        limite_com_tolerancia = _somar_minutos(regra.horario_entrada_limite, regra.tolerancia_minutos)

        if sentido == SentidoAcesso.ENTRADA:
            if hora_atual < regra.horario_entrada_inicio:
                resultado['fora_do_horario'] = True
                resultado['nivel_alerta'] = 'warning'
                resultado['alertas'].append(
                    f'Entrada antes do horário permitido para {regra.get_turno_display()} '
                    f'(início às {regra.horario_entrada_inicio:%H:%M}).'
                )
            elif hora_atual > limite_com_tolerancia:
                resultado['atraso'] = True
                resultado['fora_do_horario'] = True
                resultado['nivel_alerta'] = 'warning'
                resultado['alertas'].append(
                    f'Atraso na entrada: limite {regra.horario_entrada_limite:%H:%M} '
                    f'(+{regra.tolerancia_minutos} min de tolerância).'
                )
        elif sentido == SentidoAcesso.SAIDA:
            if hora_atual < regra.horario_saida_inicio:
                resultado['fora_do_horario'] = True
                resultado['nivel_alerta'] = 'warning'
                resultado['alertas'].append(
                    f'Saída antecipada: horário regular de saída inicia às {regra.horario_saida_inicio:%H:%M}.'
                )
            elif hora_atual > regra.horario_saida_fim:
                resultado['fora_do_horario'] = True
                resultado['nivel_alerta'] = 'warning'
                resultado['alertas'].append(
                    f'Saída após o horário previsto ({regra.horario_saida_fim:%H:%M}).'
                )
    elif pessoa.tipo == TipoPessoa.VISITANTE:
        resultado['alertas'].append('Visitante: confirmar documento e destino antes de liberar.')
    elif pessoa.tipo == TipoPessoa.ALUNO and sentido == SentidoAcesso.SAIDA and pessoa.menor_de_idade:
        resultado['fora_do_horario'] = True

    if pessoa.tipo == TipoPessoa.ALUNO and sentido == SentidoAcesso.SAIDA and pessoa.menor_de_idade:
        solicitacao = obter_solicitacao_recente_aluno(pessoa)
        resultado['solicitacao_saida'] = solicitacao

        exige_autorizacao = resultado['fora_do_horario'] or (
            solicitacao is not None and solicitacao.status != StatusSolicitacao.AUTORIZADA
        )
        resultado['requer_autorizacao_responsavel'] = exige_autorizacao

        if exige_autorizacao:
            if solicitacao and solicitacao.status == StatusSolicitacao.AUTORIZADA:
                resultado['pode_liberar'] = True
                resultado['nivel_alerta'] = 'ok'
                resultado['alertas'].append(
                    f'Saída autorizada pelo responsável via WhatsApp ({solicitacao.responsavel.nome if solicitacao.responsavel else "responsável"}).'
                )
            elif solicitacao and solicitacao.status == StatusSolicitacao.PENDENTE:
                resultado['autorizado'] = False
                resultado['pode_liberar'] = False
                resultado['nivel_alerta'] = 'warning'
                resultado['alertas'].append(
                    'Aguardando autorização do responsável via WhatsApp para liberar saída de aluno menor.'
                )
            elif solicitacao and solicitacao.status in (StatusSolicitacao.NEGADA, StatusSolicitacao.EXPIRADA):
                resultado['autorizado'] = False
                resultado['pode_liberar'] = False
                resultado['nivel_alerta'] = 'danger'
                resultado['alertas'].append(
                    f'Solicitação de saída {solicitacao.get_status_display().lower()}. Saída de aluno menor bloqueada.'
                )
            else:
                resultado['autorizado'] = False
                resultado['pode_liberar'] = False
                resultado['nivel_alerta'] = 'danger'
                resultado['alertas'].append(
                    'Aluno menor fora da janela regular de saída: solicite autorização do responsável via WhatsApp.'
                )

    return resultado

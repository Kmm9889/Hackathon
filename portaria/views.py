import csv
import io
import json
import logging
from datetime import datetime

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from portaria.forms import PerfilGrupoForm, RegraAcessoForm
from portaria.models import (
    DecisaoPorteiro,
    LogConsultaBiometrica,
    MetodoAcesso,
    Pessoa,
    RegistroAcesso,
    RegraAcesso,
    SentidoAcesso,
    SolicitacaoSaida,
    StatusSolicitacao,
    TipoPessoa,
    Veiculo,
)
from portaria.permissions import (
    GRUPO_ADMINISTRADOR,
    contar_administradores_ativos,
    obter_url_destino_usuario,
    requer_perfil_administrador,
    requer_perfil_portaria,
    usuario_eh_administrador,
    usuario_eh_porteiro,
    usuario_pode_exportar_csv,
)
from portaria.services.auditoria import obter_ip_cliente, registrar_log_biometrico
from portaria.services.facial import (
    carregar_imagem_bytes,
    decodificar_imagem_base64,
    gerar_e_salvar_encoding,
    identificar_rosto,
)
from portaria.services.regras import avaliar_horario_acesso, expirar_solicitacoes_vencidas
from portaria.services.whatsapp import WhatsAppService

try:
    import barcode
    from barcode.writer import ImageWriter
except Exception:  # pragma: no cover - dependência opcional em runtime degradado
    barcode = None
    ImageWriter = None

logger = logging.getLogger('portaria.security')


def _json_body(request) -> dict:
    if not request.body:
        return {}
    try:
        return json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return {}


def _gerar_barcode_png(codigo: str) -> bytes:
    if barcode is None or ImageWriter is None:
        raise RuntimeError('Biblioteca de código de barras indisponível.')
    buffer = io.BytesIO()
    code128 = barcode.get('code128', str(codigo), writer=ImageWriter())
    code128.write(
        buffer,
        options={
            'module_height': 12.0,
            'module_width': 0.35,
            'font_size': 10,
            'text_distance': 4.0,
            'quiet_zone': 3.0,
            'write_text': True,
        },
    )
    return buffer.getvalue()


def _csv_seguro(valor) -> str:
    """Evita injeção de fórmulas quando o CSV é aberto no Excel/LibreOffice."""
    texto = '' if valor is None else str(valor)
    if texto.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + texto
    return texto


def _serializar_solicitacao(solicitacao: SolicitacaoSaida | None) -> dict | None:
    if not solicitacao:
        return None
    solicitacao.verificar_expiracao()
    return {
        'id': solicitacao.id,
        'status': solicitacao.status,
        'status_display': solicitacao.get_status_display(),
        'motivo': solicitacao.motivo,
        'segundos_restantes': solicitacao.segundos_restantes,
        'data_hora_solicitacao': timezone.localtime(solicitacao.data_hora_solicitacao).strftime('%d/%m/%Y %H:%M:%S'),
        'data_hora_expiracao': timezone.localtime(solicitacao.data_hora_expiracao).strftime('%H:%M:%S'),
        'data_hora_resposta': (
            timezone.localtime(solicitacao.data_hora_resposta).strftime('%d/%m/%Y %H:%M:%S')
            if solicitacao.data_hora_resposta
            else None
        ),
        'envio_whatsapp_sucesso': solicitacao.envio_whatsapp_sucesso,
        # O detalhe técnico fica no banco/log; a API devolve só um aviso simples.
        'erro_envio': (
            'Falha ao enviar a mensagem pelo WhatsApp.'
            if solicitacao.erro_envio and not solicitacao.envio_whatsapp_sucesso
            else ''
        ),
        'responsavel_nome': solicitacao.responsavel.nome if solicitacao.responsavel else '',
        'responsavel_telefone': solicitacao.responsavel.telefone if solicitacao.responsavel else '',
    }


def _serializar_pessoa_para_portaria(pessoa: Pessoa, sentido: str, confianca: float | None = None) -> dict:
    avaliacao = avaliar_horario_acesso(pessoa, sentido=sentido)
    resp = pessoa.responsavel_principal()
    foto_url = reverse('portaria:foto_pessoa', args=[pessoa.id]) + '?inline=1' if pessoa.foto else None

    return {
        'id': pessoa.id,
        'nome': pessoa.nome,
        'tipo': pessoa.tipo,
        'tipo_display': pessoa.get_tipo_display(),
        'matricula': pessoa.matricula or '',
        'documento': pessoa.documento or '',
        'curso': pessoa.curso or '',
        'turno': pessoa.turno,
        'turno_display': pessoa.get_turno_display(),
        'modalidade': pessoa.modalidade,
        'modalidade_display': pessoa.get_modalidade_display(),
        'menor_de_idade': pessoa.menor_de_idade,
        'idade': pessoa.idade,
        'ativo': pessoa.ativo,
        'foto_url': foto_url,
        'confianca': confianca,
        'veiculos': [
            {'id': v.id, 'placa': v.placa, 'modelo': v.modelo, 'cor': v.cor}
            for v in pessoa.veiculos.filter(ativo=True)
        ],
        'responsavel': (
            {
                'id': resp.id,
                'nome': resp.nome,
                'telefone': resp.telefone,
                'vinculo': resp.vinculo,
                'consentimento_lgpd': resp.consentimento_lgpd,
            }
            if resp
            else None
        ),
        'avaliacao': {
            'autorizado': avaliacao['autorizado'],
            'atraso': avaliacao['atraso'],
            'fora_do_horario': avaliacao['fora_do_horario'],
            'requer_autorizacao_responsavel': avaliacao['requer_autorizacao_responsavel'],
            'pode_liberar': avaliacao['pode_liberar'],
            'nivel_alerta': avaliacao['nivel_alerta'],
            'alertas': avaliacao['alertas'],
            'regra_nome': avaliacao['regra'].nome if avaliacao['regra'] else 'Sem regra específica',
        },
        'solicitacao_saida': _serializar_solicitacao(avaliacao['solicitacao_saida']),
    }


@login_required
def inicio(request):
    return redirect(obter_url_destino_usuario(request.user))


@login_required
def meus_dados(request):
    """Área restrita ao usuário autenticado: exibe somente seus próprios dados e registros."""
    pessoa_id_param = (request.GET.get('pessoa_id') or '').strip()
    if pessoa_id_param:
        pessoa_propria = Pessoa.objects.filter(usuario=request.user).only('id').first()
        id_proprio = str(pessoa_propria.id) if pessoa_propria else ''
        if pessoa_id_param != id_proprio:
            logger.warning(
                'Tentativa de acesso a dados de outra pessoa: user_id=%s path=%s ip=%s',
                request.user.id,
                request.get_full_path(),
                obter_ip_cliente(request),
            )
            registrar_log_biometrico(
                request.user,
                pessoa=None,
                acao='ACESSO_NEGADO_DADOS',
                detalhes=f'Tentativa de acessar dados de outra pessoa: pessoa_id={pessoa_id_param[:40]}',
                request=request,
            )
            messages.warning(request, 'Você não tem acesso a essa área.')
            return redirect('portaria:meus_dados')

    pessoa = (
        Pessoa.objects.filter(usuario=request.user)
        .prefetch_related('responsaveis', 'veiculos')
        .first()
    )
    registros_qs = (
        RegistroAcesso.objects.filter(pessoa__usuario=request.user)
        .select_related('veiculo', 'pessoa')
        .order_by('-data_hora')
    )
    solicitacoes = (
        SolicitacaoSaida.objects.filter(aluno__usuario=request.user)
        .select_related('responsavel')
        .order_by('-data_hora_solicitacao')[:10]
    )

    paginator = Paginator(registros_qs, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    resumo = {
        'total': registros_qs.count(),
        'entradas': registros_qs.filter(sentido=SentidoAcesso.ENTRADA).count(),
        'saidas': registros_qs.filter(sentido=SentidoAcesso.SAIDA).count(),
        'atrasos': registros_qs.filter(atraso=True).count(),
    }
    return render(
        request,
        'portaria/meus_dados.html',
        {
            'pessoa': pessoa,
            'page_obj': page_obj,
            'resumo': resumo,
            'solicitacoes': solicitacoes,
        },
    )


@requer_perfil_portaria
def tela_portaria(request):
    expirar_solicitacoes_vencidas()
    ultimos_registros = (
        RegistroAcesso.objects.select_related('pessoa', 'veiculo', 'porteiro')
        .order_by('-data_hora')[:12]
    )
    solicitacoes_pendentes = (
        SolicitacaoSaida.objects.select_related('aluno', 'responsavel')
        .filter(status=StatusSolicitacao.PENDENTE)
        .order_by('-data_hora_solicitacao')[:8]
    )
    return render(
        request,
        'portaria/tela_portaria.html',
        {
            'ultimos_registros': ultimos_registros,
            'solicitacoes_pendentes': solicitacoes_pendentes,
            'whatsapp_enabled': WhatsAppService.configurado(),
            'modo_simulacao_disponivel': settings.DEBUG or not WhatsAppService.configurado(),
            'eh_admin': usuario_eh_administrador(request.user),
        },
    )


@login_required
@require_GET
def foto_pessoa(request, pessoa_id: int):
    pessoa = get_object_or_404(Pessoa, pk=pessoa_id)
    eh_dono = pessoa.usuario_id is not None and pessoa.usuario_id == request.user.id
    if not eh_dono and not usuario_eh_porteiro(request.user):
        raise PermissionDenied('Você não tem permissão para visualizar a foto de outra pessoa.')
    if not pessoa.foto:
        raise Http404('Foto não cadastrada.')
    if not eh_dono:
        registrar_log_biometrico(
            request.user,
            pessoa=pessoa,
            acao='VISUALIZAR_FOTO',
            detalhes='Visualização de foto biométrica de outra pessoa.',
            request=request,
        )
    return FileResponse(pessoa.foto.open('rb'), content_type='image/jpeg')


@login_required
@require_GET
def barcode_pessoa(request, pessoa_id: int):
    pessoa = get_object_or_404(Pessoa, pk=pessoa_id)
    eh_dono = pessoa.usuario_id is not None and pessoa.usuario_id == request.user.id
    if not eh_dono and not usuario_eh_porteiro(request.user):
        raise PermissionDenied('Você não tem permissão para visualizar o código de barras.')
    if not pessoa.codigo_barras:
        raise Http404('Código de barras não cadastrado.')

    try:
        png = _gerar_barcode_png(pessoa.codigo_barras)
    except Exception:
        logger.exception(
            'Falha ao gerar código de barras: pessoa_id=%s user_id=%s',
            pessoa.id,
            request.user.id,
        )
        return HttpResponse('Não foi possível gerar o código de barras.', status=500)

    resposta = HttpResponse(png, content_type='image/png')
    resposta['Content-Disposition'] = f'inline; filename="codigo-barras-{pessoa.pk}.png"'
    return resposta


@requer_perfil_portaria
@require_POST
def api_identificar_rosto(request):
    sentido = SentidoAcesso.SAIDA
    data = _json_body(request)
    if data:
        sentido = data.get('sentido', SentidoAcesso.ENTRADA)
        img = decodificar_imagem_base64(data.get('imagem', ''))
    else:
        sentido = request.POST.get('sentido', SentidoAcesso.ENTRADA)
        arquivo = request.FILES.get('imagem')
        img = carregar_imagem_bytes(arquivo.read()) if arquivo else None

    if sentido not in (SentidoAcesso.ENTRADA, SentidoAcesso.SAIDA):
        sentido = SentidoAcesso.ENTRADA

    res = identificar_rosto(img)
    status_res = res.get('status')

    if status_res == 'reconhecido':
        pessoa = res['pessoa']
        registrar_log_biometrico(
            request.user,
            pessoa=pessoa,
            acao='RECONHECIMENTO_FACIAL',
            detalhes=f'Reconhecido na portaria ({sentido}) com confiança {res["confianca"]}%.',
            request=request,
        )
        return JsonResponse(
            {
                'status': 'reconhecido',
                'pessoa': _serializar_pessoa_para_portaria(pessoa, sentido, confianca=res['confianca']),
            }
        )

    registrar_log_biometrico(
        request.user,
        pessoa=None,
        acao='RECONHECIMENTO_FACIAL',
        detalhes=f'Tentativa ({status_res}): {res.get("mensagem", "")}',
        request=request,
    )
    return JsonResponse(res)


@requer_perfil_portaria
@require_GET
def api_buscar_pessoa(request):
    q = (request.GET.get('q') or '').strip()
    sentido = request.GET.get('sentido', SentidoAcesso.ENTRADA)
    if sentido not in (SentidoAcesso.ENTRADA, SentidoAcesso.SAIDA):
        sentido = SentidoAcesso.ENTRADA

    if not q:
        return JsonResponse({'resultados': []})

    pessoas = (
        Pessoa.objects.filter(
            Q(nome__icontains=q) | Q(matricula__icontains=q) | Q(documento__icontains=q)
        )
        .prefetch_related('responsaveis', 'veiculos')
        .order_by('nome')[:12]
    )

    registrar_log_biometrico(
        request.user,
        pessoa=None,
        acao='CONSULTA_MANUAL',
        detalhes=f'Busca manual na portaria por: "{q[:80]}"',
        request=request,
    )

    resultados = [_serializar_pessoa_para_portaria(p, sentido) for p in pessoas]
    return JsonResponse({'resultados': resultados})


@requer_perfil_portaria
@require_POST
def api_buscar_por_codigo_barras(request):
    data = _json_body(request)
    codigo = (data.get('codigo') or '').strip()
    sentido = data.get('sentido', SentidoAcesso.ENTRADA)
    if sentido not in (SentidoAcesso.ENTRADA, SentidoAcesso.SAIDA):
        sentido = SentidoAcesso.ENTRADA

    if not codigo:
        return JsonResponse(
            {'ok': False, 'erro': 'Informe o código de barras para consulta.'},
            status=400,
        )

    pessoa = (
        Pessoa.objects.filter(codigo_barras=codigo, ativo=True)
        .prefetch_related('responsaveis', 'veiculos')
        .first()
    )
    registrar_log_biometrico(
        request.user,
        pessoa=pessoa,
        acao='LEITURA_CODIGO_BARRAS',
        detalhes=(
            f'Leitura de código "{codigo[:64]}": '
            + (f'pessoa={pessoa.nome} (id={pessoa.pk})' if pessoa else 'não encontrado')
        ),
        request=request,
    )

    if not pessoa:
        return JsonResponse(
            {
                'ok': False,
                'erro': 'Código de barras não encontrado. Verifique o código e tente novamente.',
            },
            status=404,
        )

    return JsonResponse(
        {'ok': True, 'pessoa': _serializar_pessoa_para_portaria(pessoa, sentido)}
    )


@requer_perfil_portaria
@require_GET
def api_detalhe_pessoa(request, pessoa_id: int):
    sentido = request.GET.get('sentido', SentidoAcesso.ENTRADA)
    if sentido not in (SentidoAcesso.ENTRADA, SentidoAcesso.SAIDA):
        sentido = SentidoAcesso.ENTRADA
    pessoa = get_object_or_404(Pessoa.objects.prefetch_related('responsaveis', 'veiculos'), pk=pessoa_id)
    if pessoa.usuario_id != request.user.id:
        registrar_log_biometrico(
            request.user,
            pessoa=pessoa,
            acao='CONSULTA_PESSOA',
            detalhes='Consulta detalhada de dados na tela da portaria.',
            request=request,
        )
    return JsonResponse({'pessoa': _serializar_pessoa_para_portaria(pessoa, sentido)})


@requer_perfil_portaria
@require_POST
def api_registrar_acesso(request):
    data = _json_body(request)
    pessoa_id = data.get('pessoa_id')
    sentido = data.get('sentido', SentidoAcesso.ENTRADA)
    metodo = data.get('metodo', MetodoAcesso.MANUAL)
    decisao = data.get('decisao', DecisaoPorteiro.LIBERADO)
    observacao = (data.get('observacao') or '').strip()
    destino = (data.get('destino') or '').strip()
    placa = (data.get('placa') or '').strip().upper()
    modelo_veiculo = (data.get('modelo_veiculo') or '').strip()

    if not pessoa_id:
        return JsonResponse({'ok': False, 'erro': 'Pessoa não informada.'}, status=400)
    if sentido not in (SentidoAcesso.ENTRADA, SentidoAcesso.SAIDA):
        return JsonResponse({'ok': False, 'erro': 'Sentido inválido.'}, status=400)
    if decisao not in (DecisaoPorteiro.LIBERADO, DecisaoPorteiro.NEGADO):
        return JsonResponse({'ok': False, 'erro': 'Decisão inválida.'}, status=400)
    if metodo not in (MetodoAcesso.FACIAL, MetodoAcesso.MANUAL):
        metodo = MetodoAcesso.MANUAL

    pessoa = get_object_or_404(Pessoa, pk=pessoa_id)
    avaliacao = avaliar_horario_acesso(pessoa, sentido=sentido)

    if decisao == DecisaoPorteiro.LIBERADO and not avaliacao['pode_liberar']:
        motivo_bloqueio = avaliacao['alertas'][0] if avaliacao['alertas'] else 'Liberação bloqueada pela regra vigente.'
        return JsonResponse({'ok': False, 'erro': motivo_bloqueio}, status=409)

    veiculo = None
    if placa:
        veiculo, _ = Veiculo.objects.get_or_create(
            placa=placa,
            defaults={'modelo': modelo_veiculo or 'Não informado', 'dono': pessoa},
        )

    registro = RegistroAcesso.objects.create(
        pessoa=pessoa,
        veiculo=veiculo,
        sentido=sentido,
        metodo=metodo,
        decisao=decisao,
        porteiro=request.user,
        atraso=avaliacao['atraso'] if decisao == DecisaoPorteiro.LIBERADO else False,
        fora_do_horario=avaliacao['fora_do_horario'],
        destino=destino,
        observacao=observacao,
        solicitacao_saida=avaliacao['solicitacao_saida'],
    )

    aviso_whatsapp = None
    if decisao == DecisaoPorteiro.LIBERADO and pessoa.menor_de_idade and pessoa.tipo == TipoPessoa.ALUNO:
        hora_str = timezone.localtime(registro.data_hora).strftime('%H:%M')
        if sentido == SentidoAcesso.ENTRADA and registro.atraso:
            aviso_whatsapp = WhatsAppService.enviar_aviso_responsavel(pessoa, 'ATRASO NA ENTRADA', hora_str)
        elif sentido == SentidoAcesso.SAIDA:
            aviso_whatsapp = WhatsAppService.enviar_aviso_responsavel(pessoa, 'SAÍDA DO CAMPUS', hora_str)

    return JsonResponse(
        {
            'ok': True,
            'registro': {
                'id': registro.id,
                'pessoa': pessoa.nome,
                'sentido': registro.get_sentido_display(),
                'decisao': registro.get_decisao_display(),
                'atraso': registro.atraso,
                'data_hora': timezone.localtime(registro.data_hora).strftime('%d/%m/%Y %H:%M:%S'),
            },
            'aviso_whatsapp': aviso_whatsapp,
        }
    )


@requer_perfil_portaria
@require_POST
def api_registrar_visitante(request):
    data = _json_body(request)
    nome = (data.get('nome') or '').strip()
    documento = (data.get('documento') or '').strip()
    destino = (data.get('destino') or '').strip()
    placa = (data.get('placa') or '').strip().upper()
    modelo = (data.get('modelo') or '').strip()
    sentido = data.get('sentido', SentidoAcesso.ENTRADA)
    decisao = data.get('decisao', DecisaoPorteiro.LIBERADO)
    observacao = (data.get('observacao') or '').strip()

    if not nome or not documento or not destino:
        return JsonResponse(
            {'ok': False, 'erro': 'Informe nome, documento e destino do visitante.'},
            status=400,
        )

    pessoa = Pessoa.objects.filter(tipo=TipoPessoa.VISITANTE, documento=documento).first()
    if not pessoa:
        pessoa = Pessoa.objects.create(
            nome=nome,
            tipo=TipoPessoa.VISITANTE,
            documento=documento,
            curso=f'Destino: {destino}',
            ativo=True,
        )
    else:
        pessoa.nome = nome
        pessoa.curso = f'Destino: {destino}'
        pessoa.save(update_fields=['nome', 'curso'])

    veiculo = None
    if placa:
        veiculo, _ = Veiculo.objects.get_or_create(
            placa=placa,
            defaults={'modelo': modelo or 'Visitante', 'dono': pessoa},
        )

    registro = RegistroAcesso.objects.create(
        pessoa=pessoa,
        veiculo=veiculo,
        sentido=sentido if sentido in (SentidoAcesso.ENTRADA, SentidoAcesso.SAIDA) else SentidoAcesso.ENTRADA,
        metodo=MetodoAcesso.MANUAL,
        decisao=decisao if decisao in (DecisaoPorteiro.LIBERADO, DecisaoPorteiro.NEGADO) else DecisaoPorteiro.LIBERADO,
        porteiro=request.user,
        destino=destino,
        observacao=observacao,
    )

    return JsonResponse(
        {
            'ok': True,
            'registro_id': registro.id,
            'mensagem': f'Visitante {pessoa.nome} registrado ({registro.get_decisao_display()}).',
        }
    )


@requer_perfil_portaria
@require_POST
def api_criar_solicitacao_saida(request):
    data = _json_body(request)
    aluno_id = data.get('aluno_id')
    motivo = (data.get('motivo') or '').strip() or 'Solicitação de saída antecipada na portaria'

    aluno = get_object_or_404(Pessoa, pk=aluno_id)
    if not aluno.menor_de_idade:
        return JsonResponse({'ok': False, 'erro': 'Apenas alunos menores exigem autorização de saída.'}, status=400)

    responsavel = aluno.responsavel_principal()
    if not responsavel:
        return JsonResponse({'ok': False, 'erro': 'Aluno menor sem responsável cadastrado.'}, status=400)

    expirar_solicitacoes_vencidas(aluno=aluno)
    solicitacao = SolicitacaoSaida.objects.create(
        aluno=aluno,
        responsavel=responsavel,
        porteiro=request.user,
        motivo=motivo,
    )
    envio = WhatsAppService.enviar_solicitacao_saida(solicitacao)
    return JsonResponse(
        {
            'ok': True,
            'solicitacao': _serializar_solicitacao(solicitacao),
            'envio': envio,
        }
    )


@requer_perfil_portaria
@require_GET
def api_status_solicitacao_saida(request, solicitacao_id: int):
    solicitacao = get_object_or_404(SolicitacaoSaida.objects.select_related('responsavel'), pk=solicitacao_id)
    return JsonResponse({'solicitacao': _serializar_solicitacao(solicitacao)})


@requer_perfil_portaria
@require_POST
def api_simular_resposta_whatsapp(request, solicitacao_id: int):
    """Endpoint auxiliar para demonstração local quando WHATSAPP_ENABLED=False ou DEBUG=True."""
    if not (settings.DEBUG or not WhatsAppService.configurado()):
        return JsonResponse({'ok': False, 'erro': 'Simulação desabilitada em produção.'}, status=403)

    solicitacao = get_object_or_404(SolicitacaoSaida.objects.select_related('responsavel'), pk=solicitacao_id)
    data = _json_body(request)
    acao = (data.get('acao') or '').upper()
    telefone = data.get('telefone') or (solicitacao.responsavel.telefone if solicitacao.responsavel else '')

    res = WhatsAppService.processar_decisao(
        remetente_telefone=telefone,
        texto_ou_payload=f'{acao}_{solicitacao.id}',
        raw_payload=f'SIMULACAO_DEMO:{acao}',
    )
    solicitacao.refresh_from_db()
    return JsonResponse(
        {
            'ok': res.get('atualizado', False),
            'resultado': res,
            'solicitacao': _serializar_solicitacao(solicitacao),
        }
    )


@csrf_exempt
@require_http_methods(['GET', 'POST'])
def webhook_whatsapp(request):
    """Webhook oficial da WhatsApp Cloud API (Meta)."""
    if request.method == 'GET':
        mode = request.GET.get('hub.mode')
        token = request.GET.get('hub.verify_token')
        challenge = request.GET.get('hub.challenge', '')
        if mode == 'subscribe' and token == settings.WHATSAPP_VERIFY_TOKEN:
            return HttpResponse(challenge, status=200)
        return HttpResponse('Token de verificação inválido.', status=403)

    signature = request.headers.get('X-Hub-Signature-256', '')
    if not WhatsAppService.verificar_assinatura_webhook(request.body, signature):
        return JsonResponse({'erro': 'Assinatura inválida.'}, status=403)

    payload = _json_body(request)
    resultados = WhatsAppService.processar_webhook_payload(payload)
    return JsonResponse({'status': 'ok', 'processados': resultados})


def _filtrar_historico(request):
    qs = RegistroAcesso.objects.select_related('pessoa', 'veiculo', 'porteiro').order_by('-data_hora')
    q = (request.GET.get('q') or '').strip()
    tipo = (request.GET.get('tipo') or '').strip()
    sentido = (request.GET.get('sentido') or '').strip()
    decisao = (request.GET.get('decisao') or '').strip()
    atraso = (request.GET.get('atraso') or '').strip()
    data_inicio = (request.GET.get('data_inicio') or '').strip()
    data_fim = (request.GET.get('data_fim') or '').strip()

    if q:
        qs = qs.filter(
            Q(pessoa__nome__icontains=q)
            | Q(pessoa__matricula__icontains=q)
            | Q(pessoa__documento__icontains=q)
            | Q(veiculo__placa__icontains=q)
            | Q(destino__icontains=q)
        )
    if tipo:
        qs = qs.filter(pessoa__tipo=tipo)
    if sentido:
        qs = qs.filter(sentido=sentido)
    if decisao:
        qs = qs.filter(decisao=decisao)
    if atraso == 'sim':
        qs = qs.filter(atraso=True)
    elif atraso == 'nao':
        qs = qs.filter(atraso=False)
    if data_inicio:
        try:
            dt_ini = datetime.strptime(data_inicio, '%Y-%m-%d').date()
            qs = qs.filter(data_hora__date__gte=dt_ini)
        except ValueError:
            pass
    if data_fim:
        try:
            dt_f = datetime.strptime(data_fim, '%Y-%m-%d').date()
            qs = qs.filter(data_hora__date__lte=dt_f)
        except ValueError:
            pass

    return qs, {
        'q': q,
        'tipo': tipo,
        'sentido': sentido,
        'decisao': decisao,
        'atraso': atraso,
        'data_inicio': data_inicio,
        'data_fim': data_fim,
    }


@requer_perfil_portaria
def historico_acessos(request):
    qs, filtros = _filtrar_historico(request)
    registrar_log_biometrico(
        request.user,
        pessoa=None,
        acao='CONSULTA_HISTORICO',
        detalhes=f'Consulta ao histórico completo. Filtros: {filtros}',
        request=request,
    )
    resumo = {
        'total': qs.count(),
        'entradas': qs.filter(sentido=SentidoAcesso.ENTRADA).count(),
        'saidas': qs.filter(sentido=SentidoAcesso.SAIDA).count(),
        'atrasos': qs.filter(atraso=True).count(),
        'pendentes': SolicitacaoSaida.objects.filter(status=StatusSolicitacao.PENDENTE).count(),
    }
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(
        request,
        'portaria/historico.html',
        {
            'page_obj': page_obj,
            'filtros': filtros,
            'tipos': TipoPessoa.choices,
            'eh_admin': usuario_eh_administrador(request.user),
            'pode_exportar': usuario_pode_exportar_csv(request.user),
            'resumo': resumo,
        },
    )


@requer_perfil_administrador
def exportar_historico_csv(request):
    qs, filtros = _filtrar_historico(request)
    registrar_log_biometrico(
        request.user,
        pessoa=None,
        acao='EXPORTAR_HISTORICO',
        detalhes=f'Exportação CSV com filtros: {filtros}',
        request=request,
    )

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="historico_acessos_ifnmg.csv"'
    response.write('\ufeff')  # BOM UTF-8 para compatibilidade direta com Excel

    writer = csv.writer(response, delimiter=';')
    writer.writerow(
        [
            'Data/Hora',
            'Pessoa',
            'Tipo',
            'Matrícula/Doc',
            'Curso/Setor',
            'Turno',
            'Modalidade',
            'Sentido',
            'Método',
            'Decisão',
            'Atraso',
            'Fora do Horário',
            'Placa Veículo',
            'Destino',
            'Porteiro',
            'Observação',
        ]
    )

    for reg in qs.iterator():
        writer.writerow(
            [
                timezone.localtime(reg.data_hora).strftime('%d/%m/%Y %H:%M:%S'),
                _csv_seguro(reg.pessoa.nome),
                reg.pessoa.get_tipo_display(),
                _csv_seguro(reg.pessoa.matricula or reg.pessoa.documento or ''),
                _csv_seguro(reg.pessoa.curso),
                reg.pessoa.get_turno_display(),
                reg.pessoa.get_modalidade_display(),
                reg.get_sentido_display(),
                reg.get_metodo_display(),
                reg.get_decisao_display(),
                'Sim' if reg.atraso else 'Não',
                'Sim' if reg.fora_do_horario else 'Não',
                _csv_seguro(reg.veiculo.placa if reg.veiculo else ''),
                _csv_seguro(reg.destino),
                _csv_seguro(reg.porteiro.username if reg.porteiro else ''),
                _csv_seguro(reg.observacao),
            ]
        )

    return response


@requer_perfil_administrador
@require_http_methods(['GET', 'POST'])
def painel_administrativo(request):
    expirar_solicitacoes_vencidas()
    hoje = timezone.localdate()
    User = get_user_model()

    form_regra = RegraAcessoForm()
    form_grupo = PerfilGrupoForm()

    if request.method == 'POST':
        acao = request.POST.get('acao_painel')
        if acao == 'nova_regra':
            form_regra = RegraAcessoForm(request.POST)
            if form_regra.is_valid():
                form_regra.save()
                messages.success(request, 'Regra de horário cadastrada com sucesso.')
                return redirect('portaria:painel_administrativo')
            messages.error(request, 'Verifique os campos da regra de horário.')
            logger.info(
                'Painel: regra de horário inválida. user=%s erros=%s',
                request.user.pk,
                form_regra.errors.as_json(),
            )
        elif acao == 'gerar_encoding':
            pessoa_id = request.POST.get('pessoa_id')
            pessoa = get_object_or_404(Pessoa, pk=pessoa_id)
            ok, msg = gerar_e_salvar_encoding(pessoa)
            if ok:
                registrar_log_biometrico(
                    request.user,
                    pessoa=pessoa,
                    acao='GERAR_ENCODING',
                    detalhes=msg,
                    request=request,
                )
                messages.success(request, f'{pessoa.nome}: {msg}')
            else:
                logger.warning(
                    'Painel: falha ao gerar encoding. user=%s pessoa=%s motivo=%s',
                    request.user.pk,
                    pessoa.pk,
                    msg,
                )
                messages.warning(request, f'{pessoa.nome}: {msg}')
            return redirect('portaria:painel_administrativo')
        elif acao == 'criar_grupo':
            form_grupo = PerfilGrupoForm(request.POST)
            if form_grupo.is_valid():
                nome_grupo = form_grupo.cleaned_data['nome'].strip()
                grupo, created = Group.objects.get_or_create(name=nome_grupo)
                grupo.permissions.set(form_grupo.cleaned_data['permissoes'])
                registrar_log_biometrico(
                    request.user,
                    pessoa=None,
                    acao='GERIR_PERFIL',
                    detalhes=f'Perfil "{grupo.name}" {"criado" if created else "atualizado"} com {grupo.permissions.count()} permissões.',
                    request=request,
                )
                messages.success(request, f'Perfil "{grupo.name}" salvo com sucesso!')
                return redirect('portaria:painel_administrativo')
            messages.error(request, 'Informe um nome válido para o perfil.')
            logger.info(
                'Painel: perfil inválido. user=%s erros=%s',
                request.user.pk,
                form_grupo.errors.as_json(),
            )
        elif acao == 'atualizar_grupo':
            grupo_id = request.POST.get('grupo_id')
            grupo = get_object_or_404(Group, pk=grupo_id)
            perm_ids = request.POST.getlist('permissoes')
            grupo.permissions.set(Permission.objects.filter(pk__in=perm_ids))
            registrar_log_biometrico(
                request.user,
                pessoa=None,
                acao='GERIR_PERFIL',
                detalhes=f'Permissões do perfil "{grupo.name}" atualizadas.',
                request=request,
            )
            messages.success(request, f'Permissões de "{grupo.name}" atualizadas.')
            return redirect('portaria:painel_administrativo')
        elif acao == 'atualizar_usuario_perfis':
            alvo_id = request.POST.get('usuario_id')
            alvo = get_object_or_404(User, pk=alvo_id)
            grupos_ids = request.POST.getlist('grupos')
            novos_grupos = list(Group.objects.filter(pk__in=grupos_ids))
            dar_admin = request.POST.get('eh_admin') == '1'

            admin_group, _ = Group.objects.get_or_create(name=GRUPO_ADMINISTRADOR)
            era_admin = usuario_eh_administrador(alvo)
            continuara_admin = dar_admin

            if era_admin and not continuara_admin:
                total_admins = contar_administradores_ativos()
                if alvo.pk == request.user.pk and total_admins <= 1:
                    messages.error(
                        request,
                        'Ação bloqueada: você é o último administrador ativo e não pode remover o próprio perfil de administração.',
                    )
                    return redirect('portaria:painel_administrativo')
                if total_admins <= 1:
                    messages.error(
                        request,
                        'Ação bloqueada: o sistema precisa manter pelo menos um administrador ativo.',
                    )
                    return redirect('portaria:painel_administrativo')

            # O checkbox "Administração" é a fonte da verdade para o perfil de direção.
            if dar_admin:
                if admin_group not in novos_grupos:
                    novos_grupos.append(admin_group)
            else:
                novos_grupos = [g for g in novos_grupos if g.id != admin_group.id]

            alvo.groups.set(novos_grupos)
            alvo.is_staff = continuara_admin
            if not continuara_admin and alvo.is_superuser:
                alvo.is_superuser = False
            alvo.save(update_fields=['is_staff', 'is_superuser'])

            registrar_log_biometrico(
                request.user,
                pessoa=getattr(alvo, 'pessoa', None),
                acao='ATRIBUIR_PERFIL',
                detalhes=f'Perfis de {alvo.email or alvo.username} atualizados: {[g.name for g in novos_grupos]}',
                request=request,
            )
            messages.success(
                request,
                f'Perfis de {alvo.email or alvo.username} atualizados com sucesso.',
            )
            return redirect('portaria:painel_administrativo')

    pessoas = Pessoa.objects.prefetch_related('responsaveis').order_by('nome')
    regras = RegraAcesso.objects.all()
    logs_lgpd = LogConsultaBiometrica.objects.select_related('usuario', 'pessoa')[:20]
    solicitacoes = SolicitacaoSaida.objects.select_related('aluno', 'responsavel')[:10]
    grupos = list(Group.objects.prefetch_related('permissions').order_by('name'))
    for grupo in grupos:
        grupo.perm_ids = set(grupo.permissions.values_list('id', flat=True))
    usuarios = list(User.objects.prefetch_related('groups', 'pessoa').order_by('email', 'username'))
    for usuario in usuarios:
        usuario.eh_admin = usuario_eh_administrador(usuario)
        usuario.grupo_ids = set(usuario.groups.values_list('id', flat=True))
    permissoes_disponiveis = (
        Permission.objects.filter(content_type__app_label__in=['portaria', 'auth'])
        .select_related('content_type')
        .order_by('content_type__app_label', 'content_type__model', 'codename')
    )

    registros_hoje = RegistroAcesso.objects.filter(data_hora__date=hoje)
    stats = {
        'pessoas_ativas': Pessoa.objects.filter(ativo=True).count(),
        'com_biometria': Pessoa.objects.filter(ativo=True, encoding_facial__isnull=False).count(),
        'acessos_hoje': registros_hoje.count(),
        'entradas_hoje': registros_hoje.filter(sentido=SentidoAcesso.ENTRADA).count(),
        'saidas_hoje': registros_hoje.filter(sentido=SentidoAcesso.SAIDA).count(),
        'atrasos_hoje': registros_hoje.filter(atraso=True).count(),
        'visitantes_hoje': registros_hoje.filter(pessoa__tipo=TipoPessoa.VISITANTE).count(),
        'solicitacoes_pendentes': SolicitacaoSaida.objects.filter(status=StatusSolicitacao.PENDENTE).count(),
        'saidas_pendentes': SolicitacaoSaida.objects.filter(status=StatusSolicitacao.PENDENTE).count(),
    }

    return render(
        request,
        'portaria/painel_admin.html',
        {
            'stats': stats,
            'pessoas': pessoas,
            'regras': regras,
            'logs_lgpd': logs_lgpd,
            'solicitacoes': solicitacoes,
            'grupos': grupos,
            'usuarios': usuarios,
            'permissoes_disponiveis': permissoes_disponiveis,
            'form_regra': form_regra,
            'form_grupo': form_grupo,
            'eh_admin': True,
        },
    )

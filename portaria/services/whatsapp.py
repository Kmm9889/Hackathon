import hashlib
import hmac
import logging

import requests
from django.conf import settings
from django.utils import timezone

from portaria.models import (
    Pessoa,
    SolicitacaoSaida,
    StatusSolicitacao,
    telefones_equivalentes,
)

logger = logging.getLogger(__name__)


class WhatsAppService:
    """Integração com WhatsApp Cloud API (Meta) para autorizações e avisos."""

    @staticmethod
    def _endpoint() -> str:
        return f'https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages'

    @staticmethod
    def _headers() -> dict:
        return {
            'Authorization': f'Bearer {settings.WHATSAPP_ACCESS_TOKEN}',
            'Content-Type': 'application/json',
        }

    @classmethod
    def configurado(cls) -> bool:
        return bool(
            settings.WHATSAPP_ENABLED
            and settings.WHATSAPP_PHONE_NUMBER_ID
            and settings.WHATSAPP_ACCESS_TOKEN
        )

    @classmethod
    def enviar_solicitacao_saida(cls, solicitacao: SolicitacaoSaida) -> dict:
        responsavel = solicitacao.responsavel
        if not responsavel:
            solicitacao.erro_envio = 'Aluno menor sem responsável cadastrado.'
            solicitacao.save(update_fields=['erro_envio'])
            return {'ok': False, 'modo': 'erro', 'mensagem': solicitacao.erro_envio}

        if not responsavel.consentimento_lgpd:
            solicitacao.erro_envio = 'Responsável sem consentimento LGPD registrado.'
            solicitacao.save(update_fields=['erro_envio'])
            return {'ok': False, 'modo': 'erro', 'mensagem': solicitacao.erro_envio}

        if not cls.configurado():
            msg = 'Modo simulação local ativo (WHATSAPP_ENABLED=False).'
            solicitacao.envio_whatsapp_sucesso = False
            solicitacao.erro_envio = msg
            solicitacao.save(update_fields=['envio_whatsapp_sucesso', 'erro_envio'])
            return {'ok': False, 'modo': 'simulacao', 'mensagem': msg}

        expira_str = timezone.localtime(solicitacao.data_hora_expiracao).strftime('%H:%M')
        payload = {
            'messaging_product': 'whatsapp',
            'to': responsavel.telefone,
            'type': 'template',
            'template': {
                'name': settings.WHATSAPP_TEMPLATE_SAIDA,
                'language': {'code': settings.WHATSAPP_TEMPLATE_LANG},
                'components': [
                    {
                        'type': 'body',
                        'parameters': [
                            {'type': 'text', 'text': responsavel.nome},
                            {'type': 'text', 'text': solicitacao.aluno.nome},
                            {'type': 'text', 'text': solicitacao.motivo},
                            {'type': 'text', 'text': expira_str},
                        ],
                    },
                    {
                        'type': 'button',
                        'sub_type': 'quick_reply',
                        'index': '0',
                        'parameters': [{'type': 'payload', 'payload': f'AUTORIZAR_{solicitacao.id}'}],
                    },
                    {
                        'type': 'button',
                        'sub_type': 'quick_reply',
                        'index': '1',
                        'parameters': [{'type': 'payload', 'payload': f'NEGAR_{solicitacao.id}'}],
                    },
                ],
            },
        }

        try:
            resp = requests.post(cls._endpoint(), headers=cls._headers(), json=payload, timeout=12)
            data = resp.json() if resp.content else {}
            if resp.ok:
                msg_id = ''
                messages = data.get('messages') or []
                if messages:
                    msg_id = messages[0].get('id', '')
                solicitacao.whatsapp_message_id = msg_id
                solicitacao.envio_whatsapp_sucesso = True
                solicitacao.erro_envio = ''
                solicitacao.save(update_fields=['whatsapp_message_id', 'envio_whatsapp_sucesso', 'erro_envio'])
                return {'ok': True, 'modo': 'producao', 'message_id': msg_id}

            erro = data.get('error', {}).get('message') or f'HTTP {resp.status_code}'
            logger.warning(
                'Falha ao enviar WhatsApp: status=%s detalhe=%s',
                resp.status_code,
                str(erro)[:500],
            )
            solicitacao.envio_whatsapp_sucesso = False
            solicitacao.erro_envio = str(erro)[:255]
            solicitacao.save(update_fields=['envio_whatsapp_sucesso', 'erro_envio'])
            return {
                'ok': False,
                'modo': 'erro',
                'mensagem': 'Não foi possível enviar a mensagem pelo WhatsApp. Tente novamente.',
            }
        except Exception as exc:
            logger.exception('Erro ao enviar mensagem WhatsApp')
            solicitacao.envio_whatsapp_sucesso = False
            solicitacao.erro_envio = str(exc)[:255]
            solicitacao.save(update_fields=['envio_whatsapp_sucesso', 'erro_envio'])
            return {
                'ok': False,
                'modo': 'erro',
                'mensagem': 'Não foi possível enviar a mensagem pelo WhatsApp. Tente novamente.',
            }

    @classmethod
    def enviar_aviso_responsavel(cls, pessoa: Pessoa, evento: str, horario_str: str) -> dict:
        """Envia aviso automático ao responsável de aluno menor em caso de atraso ou saída."""
        if not pessoa.menor_de_idade:
            return {'ok': False, 'ignorado': True, 'mensagem': 'Pessoa maior de idade.'}

        responsavel = pessoa.responsavel_principal()
        if not responsavel or not responsavel.consentimento_lgpd:
            return {'ok': False, 'ignorado': True, 'mensagem': 'Sem responsável com consentimento LGPD.'}

        if not cls.configurado():
            logger.info(
                '[WhatsApp Simulado] Aviso "%s" para %s (%s) sobre %s às %s',
                evento,
                responsavel.nome,
                responsavel.telefone,
                pessoa.nome,
                horario_str,
            )
            return {
                'ok': True,
                'modo': 'simulacao',
                'mensagem': f'Aviso simulado para {responsavel.nome} ({evento} às {horario_str}).',
            }

        payload = {
            'messaging_product': 'whatsapp',
            'to': responsavel.telefone,
            'type': 'template',
            'template': {
                'name': settings.WHATSAPP_TEMPLATE_AVISO,
                'language': {'code': settings.WHATSAPP_TEMPLATE_LANG},
                'components': [
                    {
                        'type': 'body',
                        'parameters': [
                            {'type': 'text', 'text': responsavel.nome},
                            {'type': 'text', 'text': pessoa.nome},
                            {'type': 'text', 'text': evento},
                            {'type': 'text', 'text': horario_str},
                        ],
                    }
                ],
            },
        }
        try:
            resp = requests.post(cls._endpoint(), headers=cls._headers(), json=payload, timeout=10)
            if resp.ok:
                return {'ok': True, 'modo': 'producao'}
            logger.warning(
                'Falha ao enviar aviso WhatsApp: status=%s detalhe=%s',
                resp.status_code,
                resp.text[:500],
            )
            return {
                'ok': False,
                'modo': 'erro',
                'mensagem': 'Não foi possível enviar o aviso pelo WhatsApp.',
            }
        except Exception:
            logger.exception('Erro ao enviar aviso automático WhatsApp')
            return {
                'ok': False,
                'modo': 'erro',
                'mensagem': 'Não foi possível enviar o aviso pelo WhatsApp.',
            }

    @staticmethod
    def verificar_assinatura_webhook(raw_body: bytes, signature_header: str) -> bool:
        secret = settings.WHATSAPP_APP_SECRET
        if not secret:
            return True
        if not signature_header or not signature_header.startswith('sha256='):
            return False
        esperado = 'sha256=' + hmac.new(secret.encode('utf-8'), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(esperado, signature_header)

    @classmethod
    def processar_decisao(cls, remetente_telefone: str, texto_ou_payload: str, raw_payload: str = '') -> dict:
        """
        Processa decisão recebida (via webhook Meta ou simulação) validando:
        1. Número cadastrado do responsável;
        2. Solicitação pendente e não expirada.
        """
        comando = (texto_ou_payload or '').strip().upper()
        solicitacao = None

        if '_' in comando:
            acao, _, sid = comando.partition('_')
            if sid.isdigit():
                solicitacao = SolicitacaoSaida.objects.select_related('responsavel', 'aluno').filter(pk=int(sid)).first()
                comando = acao

        if solicitacao is None:
            pendentes = (
                SolicitacaoSaida.objects.select_related('responsavel', 'aluno')
                .filter(status=StatusSolicitacao.PENDENTE)
                .order_by('-data_hora_solicitacao')
            )
            for item in pendentes:
                if item.responsavel and telefones_equivalentes(remetente_telefone, item.responsavel.telefone):
                    solicitacao = item
                    break

        if solicitacao is None:
            return {'atualizado': False, 'motivo': 'Nenhuma solicitação pendente encontrada para este número.'}

        if not solicitacao.responsavel or not telefones_equivalentes(
            remetente_telefone, solicitacao.responsavel.telefone
        ):
            logger.warning(
                'Tentativa de resposta de número não autorizado (%s) para solicitação #%s',
                remetente_telefone,
                solicitacao.id,
            )
            return {'atualizado': False, 'motivo': 'Número remetente não corresponde ao responsável cadastrado.'}

        if solicitacao.verificar_expiracao():
            return {'atualizado': False, 'motivo': 'Solicitação expirada (prazo de 10 minutos excedido).', 'solicitacao_id': solicitacao.id}

        if solicitacao.status != StatusSolicitacao.PENDENTE:
            return {'atualizado': False, 'motivo': f'Solicitação já finalizada ({solicitacao.status}).', 'solicitacao_id': solicitacao.id}

        if comando in ('AUTORIZAR', 'AUTORIZA', 'SIM', 'APPROVE'):
            novo_status = StatusSolicitacao.AUTORIZADA
        elif comando in ('NEGAR', 'NEGA', 'NAO', 'NÃO', 'DENY', 'RECUSAR'):
            novo_status = StatusSolicitacao.NEGADA
        else:
            return {'atualizado': False, 'motivo': f'Comando não reconhecido: {comando}'}

        solicitacao.status = novo_status
        solicitacao.data_hora_resposta = timezone.now()
        solicitacao.resposta_bruta = raw_payload[:1000] if raw_payload else texto_ou_payload
        solicitacao.save(update_fields=['status', 'data_hora_resposta', 'resposta_bruta'])

        return {
            'atualizado': True,
            'solicitacao_id': solicitacao.id,
            'status': solicitacao.status,
            'aluno': solicitacao.aluno.nome,
        }

    @classmethod
    def processar_webhook_payload(cls, payload: dict) -> list[dict]:
        """Extrai mensagens recebidas do webhook oficial da Meta Cloud API."""
        resultados = []
        for entry in payload.get('entry', []):
            for change in entry.get('changes', []):
                value = change.get('value', {})
                for msg in value.get('messages', []):
                    remetente = msg.get('from', '')
                    msg_type = msg.get('type', '')
                    comando = ''
                    if msg_type == 'button':
                        btn = msg.get('button', {})
                        comando = btn.get('payload') or btn.get('text') or ''
                    elif msg_type == 'interactive':
                        reply = msg.get('interactive', {}).get('button_reply', {})
                        comando = reply.get('id') or reply.get('title') or ''
                    elif msg_type == 'text':
                        comando = msg.get('text', {}).get('body', '')

                    if remetente and comando:
                        res = cls.processar_decisao(remetente, comando, raw_payload=str(msg))
                        resultados.append(res)
        return resultados

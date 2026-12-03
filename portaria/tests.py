import json
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from portaria.models import (
    DecisaoPorteiro,
    LogConsultaBiometrica,
    Modalidade,
    Pessoa,
    RegistroAcesso,
    RegraAcesso,
    Responsavel,
    SentidoAcesso,
    SolicitacaoSaida,
    StatusSolicitacao,
    TipoPessoa,
    Turno,
    Veiculo,
    normalizar_telefone,
    telefones_equivalentes,
)
from portaria.permissions import configurar_grupos_padrao
from portaria.services.facial import identificar_rosto
from portaria.services.regras import avaliar_horario_acesso
from portaria.services.whatsapp import WhatsAppService


class PortariaMVPTests(TestCase):
    def setUp(self):
        admin_group, porteiro_group = configurar_grupos_padrao()
        User = get_user_model()

        self.admin_user = User.objects.create_user(
            username='admin_test',
            password='123',
            is_staff=True,
            is_superuser=True,
        )
        self.admin_user.groups.add(admin_group)

        self.porteiro_user = User.objects.create_user(
            username='porteiro_test',
            password='123',
        )
        self.porteiro_user.groups.add(porteiro_group)

        self.regra_matutino = RegraAcesso.objects.create(
            nome='Integrado Matutino',
            tipo_pessoa=TipoPessoa.ALUNO,
            modalidade=Modalidade.INTEGRADO,
            turno=Turno.MATUTINO,
            horario_entrada_inicio=time(6, 40),
            horario_entrada_limite=time(7, 15),
            horario_saida_inicio=time(11, 30),
            horario_saida_fim=time(12, 30),
            tolerancia_minutos=10,
            ativo=True,
        )

        hoje = timezone.localdate()
        self.aluno_menor = Pessoa.objects.create(
            nome='Lucas Menor',
            tipo=TipoPessoa.ALUNO,
            matricula='2025001',
            curso='Informática',
            modalidade=Modalidade.INTEGRADO,
            turno=Turno.MATUTINO,
            data_nascimento=hoje.replace(year=hoje.year - 16),
            consentimento_biometrico=True,
            ativo=True,
        )
        self.responsavel = Responsavel.objects.create(
            aluno=self.aluno_menor,
            nome='Maria Responsável',
            telefone='38999991111',
            vinculo='Mãe',
            principal=True,
            consentimento_lgpd=True,
        )

        self.aluno_maior = Pessoa.objects.create(
            nome='Rafael Maior',
            tipo=TipoPessoa.ALUNO,
            matricula='2024002',
            curso='Sistemas de Informação',
            modalidade=Modalidade.SUPERIOR,
            turno=Turno.NOTURNO,
            data_nascimento=date(2000, 1, 15),
            consentimento_biometrico=True,
            ativo=True,
        )

    def test_telefone_normalizacao_e_equivalencia(self):
        self.assertEqual(normalizar_telefone('(38) 99999-1111'), '5538999991111')
        self.assertTrue(telefones_equivalentes('5538999991111', '553899991111'))
        self.assertFalse(telefones_equivalentes('5538999991111', '5538988887777'))

    def test_lgpd_consentimento_e_limpeza_encoding(self):
        self.assertTrue(self.aluno_menor.menor_de_idade)
        self.assertTrue(self.aluno_menor.tem_consentimento_valido())

        self.responsavel.consentimento_lgpd = False
        self.responsavel.save()
        self.assertFalse(self.aluno_menor.tem_consentimento_valido())

        self.aluno_maior.encoding_facial = [0.1, 0.2, 0.3]
        self.aluno_maior.save()
        self.aluno_maior.consentimento_biometrico = False
        self.aluno_maior.save()
        self.aluno_maior.refresh_from_db()
        self.assertIsNone(self.aluno_maior.encoding_facial)

    def test_regras_entrada_pontual_e_atraso(self):
        tz = timezone.get_current_timezone()
        hoje = timezone.localdate()

        no_horario = timezone.make_aware(datetime.combine(hoje, time(7, 10)), tz)
        av_ok = avaliar_horario_acesso(self.aluno_menor, SentidoAcesso.ENTRADA, momento=no_horario)
        self.assertFalse(av_ok['atraso'])
        self.assertFalse(av_ok['fora_do_horario'])

        atrasado = timezone.make_aware(datetime.combine(hoje, time(7, 35)), tz)
        av_atraso = avaliar_horario_acesso(self.aluno_menor, SentidoAcesso.ENTRADA, momento=atrasado)
        self.assertTrue(av_atraso['atraso'])
        self.assertTrue(av_atraso['fora_do_horario'])

    def test_saida_menor_exige_autorizacao_e_valida_webhook(self):
        tz = timezone.get_current_timezone()
        hoje = timezone.localdate()
        hora_aula = timezone.make_aware(datetime.combine(hoje, time(9, 30)), tz)

        av_bloqueado = avaliar_horario_acesso(self.aluno_menor, SentidoAcesso.SAIDA, momento=hora_aula)
        self.assertTrue(av_bloqueado['requer_autorizacao_responsavel'])
        self.assertFalse(av_bloqueado['pode_liberar'])

        solicitacao = SolicitacaoSaida.objects.create(
            aluno=self.aluno_menor,
            responsavel=self.responsavel,
            porteiro=self.porteiro_user,
            motivo='Consulta médica',
        )

        # Tentativa com número não autorizado deve ser rejeitada
        payload_invasor = {
            'entry': [
                {
                    'changes': [
                        {
                            'value': {
                                'messages': [
                                    {
                                        'from': '5538911112222',
                                        'type': 'button',
                                        'button': {'payload': f'AUTORIZAR_{solicitacao.id}'},
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
        res_invasor = WhatsAppService.processar_webhook_payload(payload_invasor)
        self.assertFalse(res_invasor[0]['atualizado'])
        solicitacao.refresh_from_db()
        self.assertEqual(solicitacao.status, StatusSolicitacao.PENDENTE)

        # Resposta do número cadastrado do responsável autoriza
        payload_resp = {
            'entry': [
                {
                    'changes': [
                        {
                            'value': {
                                'messages': [
                                    {
                                        'from': '5538999991111',
                                        'type': 'button',
                                        'button': {'payload': f'AUTORIZAR_{solicitacao.id}'},
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
        res_ok = WhatsAppService.processar_webhook_payload(payload_resp)
        self.assertTrue(res_ok[0]['atualizado'])
        solicitacao.refresh_from_db()
        self.assertEqual(solicitacao.status, StatusSolicitacao.AUTORIZADA)

        av_liberado = avaliar_horario_acesso(self.aluno_menor, SentidoAcesso.SAIDA, momento=hora_aula)
        self.assertTrue(av_liberado['pode_liberar'])

    def test_expiracao_solicitacao_10_minutos(self):
        solicitacao = SolicitacaoSaida.objects.create(
            aluno=self.aluno_menor,
            responsavel=self.responsavel,
            porteiro=self.porteiro_user,
            motivo='Teste expiração',
            data_hora_expiracao=timezone.now() - timedelta(seconds=5),
        )
        res = WhatsAppService.processar_decisao('5538999991111', f'AUTORIZAR_{solicitacao.id}')
        self.assertFalse(res['atualizado'])
        solicitacao.refresh_from_db()
        self.assertEqual(solicitacao.status, StatusSolicitacao.EXPIRADA)

    @override_settings(WHATSAPP_VERIFY_TOKEN='meu-token-teste')
    def test_webhook_get_verification(self):
        url = reverse('portaria:webhook_whatsapp')
        resp_ok = self.client.get(
            url, {'hub.mode': 'subscribe', 'hub.verify_token': 'meu-token-teste', 'hub.challenge': '998877'}
        )
        self.assertEqual(resp_ok.status_code, 200)
        self.assertEqual(resp_ok.content.decode(), '998877')

        resp_fail = self.client.get(
            url, {'hub.mode': 'subscribe', 'hub.verify_token': 'errado', 'hub.challenge': '998877'}
        )
        self.assertEqual(resp_fail.status_code, 403)

    def test_rbac_permissoes_e_fluxo_portaria(self):
        self.client.force_login(self.porteiro_user)

        self.assertEqual(self.client.get(reverse('portaria:tela_portaria')).status_code, 200)
        self.assertEqual(self.client.get(reverse('portaria:painel_administrativo')).status_code, 403)

        # Busca manual e log LGPD
        resp_busca = self.client.get(reverse('portaria:api_buscar_pessoa'), {'q': 'Lucas'})
        self.assertEqual(resp_busca.status_code, 200)
        self.assertEqual(len(resp_busca.json()['resultados']), 1)
        self.assertTrue(LogConsultaBiometrica.objects.filter(acao='CONSULTA_MANUAL').exists())

        # Registrar visitante e veículo
        resp_vis = self.client.post(
            reverse('portaria:api_registrar_visitante'),
            data=json.dumps(
                {
                    'nome': 'Visitante Teste',
                    'documento': 'MG-99.888.777',
                    'destino': 'Protocolo',
                    'placa': 'XYZ9A88',
                    'modelo': 'Uno',
                }
            ),
            content_type='application/json',
        )
        self.assertEqual(resp_vis.status_code, 200)
        self.assertTrue(Veiculo.objects.filter(placa='XYZ9A88').exists())
        self.assertTrue(RegistroAcesso.objects.filter(destino='Protocolo').exists())

        # Exportar CSV
        resp_csv = self.client.get(reverse('portaria:exportar_historico_csv'))
        self.assertEqual(resp_csv.status_code, 200)
        self.assertIn('text/csv', resp_csv['Content-Type'])
        self.assertIn('Visitante Teste', resp_csv.content.decode('utf-8'))

        # Admin acessa painel administrativo
        self.client.force_login(self.admin_user)
        self.assertEqual(self.client.get(reverse('portaria:painel_administrativo')).status_code, 200)

    @patch('portaria.services.facial.extrair_encoding_imagem')
    def test_reconhecimento_facial_matching(self, mock_extrair):
        Pessoa.objects.filter(pk=self.aluno_maior.pk).update(
            encoding_facial=[1.0, 0.0, 0.0],
            encoding_modelo='SFace',
        )
        mock_extrair.return_value = ([0.99, 0.05, 0.0], None)
        res = identificar_rosto(img_array=[[0]])
        self.assertEqual(res['status'], 'reconhecido')
        self.assertEqual(res['pessoa'].id, self.aluno_maior.id)

        mock_extrair.return_value = ([0.0, 1.0, 0.0], None)
        res_nao = identificar_rosto(img_array=[[0]])
        self.assertEqual(res_nao['status'], 'nao_reconhecido')

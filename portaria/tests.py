import json
from datetime import date, datetime, time, timedelta
from io import BytesIO, StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from portaria.models import (
    DecisaoPorteiro,
    LogConsultaBiometrica,
    MetodoAcesso,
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
from portaria.permissions import (
    GRUPO_ADMINISTRADOR,
    GRUPO_ALUNO,
    GRUPO_FUNCIONARIO,
    configurar_grupos_padrao,
)
from portaria.services.facial import (
    extrair_encoding_imagem,
    identificar_rosto,
    validar_rosto_unico,
)
from portaria.services.regras import avaliar_horario_acesso
from portaria.services.whatsapp import WhatsAppService


def imagem_teste(nome='rosto.png') -> SimpleUploadedFile:
    """Gera um arquivo PNG válido para os testes de upload de foto."""
    buffer = BytesIO()
    Image.new('RGB', (12, 12), color='white').save(buffer, format='PNG')
    return SimpleUploadedFile(nome, buffer.getvalue(), content_type='image/png')


class PortariaMVPTests(TestCase):
    def setUp(self):
        admin_group, porteiro_group, funcionario_group, aluno_group = configurar_grupos_padrao()
        self.admin_group = admin_group
        self.porteiro_group = porteiro_group
        self.funcionario_group = funcionario_group
        self.aluno_group = aluno_group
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
        resp_painel = self.client.get(reverse('portaria:painel_administrativo'))
        self.assertEqual(resp_painel.status_code, 302)
        self.assertEqual(resp_painel.url, reverse('portaria:tela_portaria'))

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

        # Porteiro consulta histórico, mas exportação CSV é exclusiva da Administração
        self.assertEqual(self.client.get(reverse('portaria:historico')).status_code, 200)
        resp_csv = self.client.get(reverse('portaria:exportar_historico_csv'))
        self.assertEqual(resp_csv.status_code, 302)
        self.assertEqual(resp_csv.url, reverse('portaria:tela_portaria'))

        # Admin exporta CSV e acessa painel administrativo
        self.client.force_login(self.admin_user)
        resp_csv = self.client.get(reverse('portaria:exportar_historico_csv'))
        self.assertEqual(resp_csv.status_code, 200)
        self.assertIn('text/csv', resp_csv['Content-Type'])
        self.assertIn('Visitante Teste', resp_csv.content.decode('utf-8'))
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

@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AutenticacaoPerfisESegurancaTests(TestCase):
    def setUp(self):
        (
            self.admin_group,
            self.porteiro_group,
            self.funcionario_group,
            self.aluno_group,
        ) = configurar_grupos_padrao()
        User = get_user_model()

        self.admin = User.objects.create_user(
            username='diretor@ifnmg.edu.br',
            email='diretor@ifnmg.edu.br',
            password='diretor123',
            first_name='Diretor',
            last_name='Geral',
            is_staff=True,
            is_superuser=True,
        )
        self.admin.groups.add(self.admin_group)

        self.porteiro = User.objects.create_user(
            username='porteiro@ifnmg.edu.br',
            email='porteiro@ifnmg.edu.br',
            password='porteiro123',
        )
        self.porteiro.groups.add(self.porteiro_group)

        self.professor = User.objects.create_user(
            username='professor@ifnmg.edu.br',
            email='professor@ifnmg.edu.br',
            password='professor123',
            first_name='Marcos',
            last_name='Almeida',
        )
        self.professor.groups.add(self.funcionario_group)

        self.aluno_a_user = User.objects.create_user(
            username='aluno1@aluno.ifnmg.edu.br',
            email='aluno1@aluno.ifnmg.edu.br',
            password='aluno123',
            first_name='Aluno',
            last_name='A',
        )
        self.aluno_a_user.groups.add(self.aluno_group)

        self.aluno_b_user = User.objects.create_user(
            username='aluno2@aluno.ifnmg.edu.br',
            email='aluno2@aluno.ifnmg.edu.br',
            password='aluno123',
            first_name='Aluno',
            last_name='B',
        )
        self.aluno_b_user.groups.add(self.aluno_group)

        self.pessoa_a = Pessoa.objects.create(
            nome='Aluno A',
            tipo=TipoPessoa.ALUNO,
            matricula='A001',
            email='aluno1@aluno.ifnmg.edu.br',
            usuario=self.aluno_a_user,
        )
        self.pessoa_b = Pessoa.objects.create(
            nome='Aluno B',
            tipo=TipoPessoa.ALUNO,
            matricula='B002',
            email='aluno2@aluno.ifnmg.edu.br',
            usuario=self.aluno_b_user,
        )
        self.pessoa_professor = Pessoa.objects.create(
            nome='Professor Marcos',
            tipo=TipoPessoa.SERVIDOR,
            matricula='SIAPE001',
            email='professor@ifnmg.edu.br',
            usuario=self.professor,
        )

        agora = timezone.now()
        self.registro_a = RegistroAcesso.objects.create(
            pessoa=self.pessoa_a,
            sentido=SentidoAcesso.ENTRADA,
            data_hora=agora,
            metodo=MetodoAcesso.MANUAL,
            decisao=DecisaoPorteiro.LIBERADO,
            destino='Entrada exclusiva A',
        )
        self.registro_b = RegistroAcesso.objects.create(
            pessoa=self.pessoa_b,
            sentido=SentidoAcesso.ENTRADA,
            data_hora=agora,
            metodo=MetodoAcesso.MANUAL,
            decisao=DecisaoPorteiro.LIBERADO,
            destino='Entrada exclusiva B',
        )
        self.registro_professor = RegistroAcesso.objects.create(
            pessoa=self.pessoa_professor,
            sentido=SentidoAcesso.ENTRADA,
            data_hora=agora,
            metodo=MetodoAcesso.MANUAL,
            decisao=DecisaoPorteiro.LIBERADO,
            destino='Entrada exclusiva Professor',
        )

    def test_cadastro_rejeita_dominio_invalido(self):
        response = self.client.post(
            reverse('cadastro'),
            {
                'nome': 'Visitante Externo',
                'email': 'visitante@gmail.com',
                'matricula': '',
                'senha': 'SenhaForte123!',
                'confirmar_senha': 'SenhaForte123!',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'e-mail institucional permitido')
        self.assertFalse(get_user_model().objects.filter(email='visitante@gmail.com').exists())

    @patch('portaria.forms.validar_rosto_unico', return_value=(True, ''))
    def test_cadastro_cria_aluno_vinculado_por_matricula(self, mock_validar):
        pessoa = Pessoa.objects.create(
            nome='Novo Aluno Vinculado',
            tipo=TipoPessoa.ALUNO,
            matricula='NOVO123',
            email='novo.aluno@aluno.ifnmg.edu.br',
        )
        response = self.client.post(
            reverse('cadastro'),
            {
                'nome': 'Novo Aluno Vinculado',
                'email': 'novo.aluno@aluno.ifnmg.edu.br',
                'matricula': 'NOVO123',
                'senha': 'SenhaForte123!',
                'confirmar_senha': 'SenhaForte123!',
                'foto': imagem_teste(),
            },
        )
        self.assertRedirects(response, reverse('portaria:meus_dados'))
        user = get_user_model().objects.get(email='novo.aluno@aluno.ifnmg.edu.br')
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.groups.filter(name=GRUPO_ALUNO).exists())
        pessoa.refresh_from_db()
        self.assertEqual(pessoa.usuario_id, user.id)
        self.assertTrue(pessoa.foto)
        self.addCleanup(pessoa.foto.delete, save=False)

    def test_cadastro_exige_foto_de_rosto(self):
        response = self.client.post(
            reverse('cadastro'),
            {
                'nome': 'Aluno Sem Foto',
                'email': 'sem.foto@aluno.ifnmg.edu.br',
                'matricula': '',
                'senha': 'SenhaForte123!',
                'confirmar_senha': 'SenhaForte123!',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'foto do rosto é obrigatória')
        self.assertFalse(
            get_user_model().objects.filter(email='sem.foto@aluno.ifnmg.edu.br').exists()
        )

    @patch(
        'portaria.forms.validar_rosto_unico',
        return_value=(False, 'Nenhum rosto foi detectado. Envie uma foto nítida.'),
    )
    def test_cadastro_rejeita_foto_sem_rosto(self, mock_validar):
        response = self.client.post(
            reverse('cadastro'),
            {
                'nome': 'Aluno Sem Rosto',
                'email': 'sem.rosto@aluno.ifnmg.edu.br',
                'matricula': '',
                'senha': 'SenhaForte123!',
                'confirmar_senha': 'SenhaForte123!',
                'foto': imagem_teste(),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Nenhum rosto foi detectado')
        self.assertFalse(
            get_user_model().objects.filter(email='sem.rosto@aluno.ifnmg.edu.br').exists()
        )

    def test_modelo_exige_foto_no_cadastro(self):
        pessoa = Pessoa(nome='Pessoa Sem Foto', tipo=TipoPessoa.ALUNO)
        with self.assertRaises(ValidationError) as contexto:
            pessoa.full_clean()
        self.assertIn('foto', contexto.exception.message_dict)

    def test_admin_form_exige_foto_e_rosto_unico(self):
        from portaria.forms import PessoaAdminForm

        sem_foto = PessoaAdminForm(data={'nome': 'Sem Foto', 'tipo': TipoPessoa.ALUNO})
        self.assertFalse(sem_foto.is_valid())
        self.assertIn('foto', sem_foto.errors)

        with patch(
            'portaria.forms.validar_rosto_unico',
            return_value=(False, 'Nenhum rosto foi detectado.'),
        ):
            sem_rosto = PessoaAdminForm(
                data={'nome': 'Sem Rosto', 'tipo': TipoPessoa.ALUNO},
                files={'foto': imagem_teste()},
            )
            self.assertFalse(sem_rosto.is_valid())
            self.assertIn('foto', sem_rosto.errors)

        with patch('portaria.forms.validar_rosto_unico', return_value=(True, '')):
            valido = PessoaAdminForm(
                data={'nome': 'Com Rosto', 'tipo': TipoPessoa.ALUNO},
                files={'foto': imagem_teste()},
            )
            self.assertTrue(valido.is_valid(), valido.errors)

    def test_validar_rosto_unico_aceita_apenas_um_rosto(self):
        with patch('portaria.services.facial._get_deepface') as deepface:
            deepface.return_value.represent.return_value = [{'embedding': [0.1]}]
            ok, erro = validar_rosto_unico('foto.png')
            self.assertTrue(ok)
            self.assertEqual(erro, '')

            deepface.return_value.represent.return_value = [{}, {}]
            ok, erro = validar_rosto_unico('foto.png')
            self.assertFalse(ok)
            self.assertIn('mais de um rosto', erro)

            deepface.return_value.represent.side_effect = ValueError('no face')
            ok, erro = validar_rosto_unico('foto.png')
            self.assertFalse(ok)
            self.assertIn('Nenhum rosto foi detectado', erro)

    def test_aluno_nao_ve_dados_de_outro_mesmo_alterando_url(self):
        self.client.force_login(self.aluno_a_user)
        response = self.client.get(
            reverse('portaria:meus_dados') + f'?pessoa_id={self.pessoa_b.id}',
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Você não tem acesso a essa área.')
        self.assertContains(response, 'Aluno A')
        self.assertNotContains(response, 'Aluno B')
        self.assertNotContains(response, 'Entrada exclusiva B')

        response_foto = self.client.get(
            reverse('portaria:foto_pessoa', args=[self.pessoa_b.id])
        )
        self.assertEqual(response_foto.status_code, 302)
        self.assertEqual(response_foto.url, reverse('portaria:meus_dados'))

    def test_professor_ve_apenas_os_proprios_dados(self):
        self.client.force_login(self.professor)
        response = self.client.get(reverse('portaria:meus_dados'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Professor Marcos')
        self.assertContains(response, 'Entrada exclusiva Professor')
        self.assertNotContains(response, 'Aluno A')
        self.assertNotContains(response, 'Aluno B')

        resp_hist = self.client.get(reverse('portaria:historico'))
        self.assertEqual(resp_hist.status_code, 302)
        self.assertEqual(resp_hist.url, reverse('portaria:meus_dados'))

    def test_diretor_ve_todos_e_exporta_csv(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('portaria:historico'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Aluno A')
        self.assertContains(response, 'Aluno B')
        self.assertContains(response, 'Professor Marcos')

        csv_response = self.client.get(reverse('portaria:exportar_historico_csv'))
        self.assertEqual(csv_response.status_code, 200)
        conteudo = csv_response.content.decode('utf-8')
        self.assertIn('Aluno A', conteudo)
        self.assertIn('Aluno B', conteudo)
        self.assertIn('Professor Marcos', conteudo)

    def test_porteiro_consulta_historico_mas_nao_exporta_csv(self):
        self.client.force_login(self.porteiro)
        self.assertEqual(self.client.get(reverse('portaria:historico')).status_code, 200)
        resp_csv = self.client.get(reverse('portaria:exportar_historico_csv'))
        self.assertEqual(resp_csv.status_code, 302)
        self.assertEqual(resp_csv.url, reverse('portaria:tela_portaria'))

    def test_ultimo_admin_nao_remove_o_proprio_perfil(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse('portaria:painel_administrativo'),
            {
                'acao_painel': 'atualizar_usuario_perfis',
                'usuario_id': self.admin.id,
                'grupos': [self.admin_group.id],
            },
        )
        self.assertRedirects(response, reverse('portaria:painel_administrativo'))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_superuser or self.admin.groups.filter(name=GRUPO_ADMINISTRADOR).exists())

    def test_admin_cria_perfil_e_atribui_a_outro_usuario(self):
        self.client.force_login(self.admin)
        permissao = Permission.objects.filter(
            content_type__app_label='portaria', codename='view_registroacesso'
        ).first()
        response = self.client.post(
            reverse('portaria:painel_administrativo'),
            {
                'acao_painel': 'criar_grupo',
                'nome': 'Coordenação de Curso',
                'permissoes': [permissao.id] if permissao else [],
            },
        )
        self.assertRedirects(response, reverse('portaria:painel_administrativo'))
        novo_grupo = Group.objects.get(name='Coordenação de Curso')
        if permissao:
            self.assertTrue(novo_grupo.permissions.filter(pk=permissao.pk).exists())

        response = self.client.post(
            reverse('portaria:painel_administrativo'),
            {
                'acao_painel': 'atualizar_usuario_perfis',
                'usuario_id': self.professor.id,
                'grupos': [novo_grupo.id],
            },
        )
        self.assertRedirects(response, reverse('portaria:painel_administrativo'))
        self.professor.refresh_from_db()
        self.assertTrue(self.professor.groups.filter(pk=novo_grupo.pk).exists())
        self.assertFalse(self.professor.is_staff)

    def test_login_redireciona_cada_perfil_para_sua_area(self):
        casos = [
            (self.admin, reverse('portaria:painel_administrativo')),
            (self.porteiro, reverse('portaria:tela_portaria')),
            (self.professor, reverse('portaria:meus_dados')),
            (self.aluno_a_user, reverse('portaria:meus_dados')),
        ]
        for usuario, destino in casos:
            self.client.logout()
            response = self.client.post(
                reverse('login'),
                {'username': usuario.email, 'password': 'aluno123' if usuario in (self.aluno_a_user, self.aluno_b_user) else (
                    'diretor123' if usuario == self.admin else (
                        'porteiro123' if usuario == self.porteiro else 'professor123'
                    )
                )},
            )
            self.assertRedirects(response, destino)

    def test_login_do_admin_redireciona_para_pagina_unificada(self):
        response = self.client.get('/admin/login/')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith('/login/'))
        self.assertIn('next=', response.url)

    def test_telas_principais_renderizam_com_design_unificado(self):
        response_login = self.client.get(reverse('login'))
        self.assertEqual(response_login.status_code, 200)
        self.assertContains(response_login, 'Acesso unificado')

        response_cadastro = self.client.get(reverse('cadastro'))
        self.assertEqual(response_cadastro.status_code, 200)
        self.assertContains(response_cadastro, 'Crie sua conta institucional')

        self.client.force_login(self.admin)
        response_painel = self.client.get(reverse('portaria:painel_administrativo'))
        self.assertEqual(response_painel.status_code, 200)
        self.assertContains(response_painel, 'Perfis existentes')
        self.assertContains(response_painel, 'Administração (direção)')

        response_admin = self.client.get(reverse('admin:index'))
        self.assertEqual(response_admin.status_code, 200)
        self.assertContains(response_admin, 'Entradas hoje')
        self.assertContains(response_admin, '/portaria/')

    def test_link_administracao_na_portaria_so_aparece_para_admin(self):
        self.client.force_login(self.porteiro)
        response_porteiro = self.client.get(reverse('portaria:tela_portaria'))
        self.assertEqual(response_porteiro.status_code, 200)
        self.assertNotContains(response_porteiro, 'href="/admin/"')

        self.client.force_login(self.admin)
        response_admin = self.client.get(reverse('portaria:tela_portaria'))
        self.assertEqual(response_admin.status_code, 200)
        self.assertContains(response_admin, 'href="/admin/"')

    def test_consulta_de_foto_de_outra_pessoa_registra_log_lgpd(self):
        self.pessoa_b.foto = SimpleUploadedFile(
            'foto_teste.jpg', b'conteudo-de-imagem-fake', content_type='image/jpeg'
        )
        self.pessoa_b.save(update_fields=['foto'])
        self.addCleanup(self.pessoa_b.foto.delete, save=False)

        self.client.force_login(self.porteiro)
        response = self.client.get(reverse('portaria:foto_pessoa', args=[self.pessoa_b.id]))
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertTrue(
            LogConsultaBiometrica.objects.filter(
                usuario=self.porteiro,
                pessoa=self.pessoa_b,
                acao='VISUALIZAR_FOTO',
            ).exists()
        )

    def test_aluno_nao_acessa_painel_administrativo_nem_exportacao(self):
        self.client.force_login(self.aluno_a_user)
        resp_painel = self.client.get(reverse('portaria:painel_administrativo'))
        self.assertEqual(resp_painel.status_code, 302)
        self.assertEqual(resp_painel.url, reverse('portaria:meus_dados'))
        resp_csv = self.client.get(reverse('portaria:exportar_historico_csv'))
        self.assertEqual(resp_csv.status_code, 302)
        self.assertEqual(resp_csv.url, reverse('portaria:meus_dados'))

    def test_login_preserva_next_para_area_administrativa(self):
        response = self.client.get(reverse('login') + '?next=/admin/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="next"')
        self.assertContains(response, 'value="/admin/"')

    def test_paginas_de_recuperacao_de_senha_renderizam(self):
        for nome in ('password_reset', 'password_reset_done', 'password_reset_complete'):
            response = self.client.get(reverse(nome))
            self.assertEqual(response.status_code, 200, nome)

    def test_consultas_e_exportacao_registram_auditoria_lgpd(self):
        self.client.force_login(self.porteiro)
        self.client.get(reverse('portaria:historico'))
        self.assertTrue(
            LogConsultaBiometrica.objects.filter(
                usuario=self.porteiro, acao='CONSULTA_HISTORICO'
            ).exists()
        )

        self.client.force_login(self.admin)
        self.client.get(reverse('portaria:exportar_historico_csv'))
        self.assertTrue(
            LogConsultaBiometrica.objects.filter(
                usuario=self.admin, acao='EXPORTAR_HISTORICO'
            ).exists()
        )

    def test_senhas_sao_armazenadas_com_hash(self):
        self.assertNotEqual(self.aluno_a_user.password, 'aluno123')
        self.assertTrue(self.aluno_a_user.password.startswith('md5$'))
        self.assertTrue(self.aluno_a_user.check_password('aluno123'))
        self.assertFalse(self.aluno_a_user.check_password('senha-errada'))

    def test_usuario_sem_perfil_admin_e_redirecionado_ao_tentar_acessar_admin(self):
        # Mesmo com is_staff=True, quem não tem o perfil de Administração não entra no Admin.
        staff_sem_admin = get_user_model().objects.create_user(
            username='staff@ifnmg.edu.br',
            email='staff@ifnmg.edu.br',
            password='staff123',
            is_staff=True,
        )
        staff_sem_admin.groups.add(self.aluno_group)

        casos = (
            (self.porteiro, reverse('portaria:tela_portaria')),
            (staff_sem_admin, reverse('portaria:meus_dados')),
        )
        for usuario, destino in casos:
            self.client.force_login(usuario)
            for url in (
                reverse('admin:index'),
                reverse('admin:auth_user_changelist'),
                reverse('admin:portaria_pessoa_changelist'),
            ):
                resp = self.client.get(url)
                self.assertEqual(
                    resp.status_code,
                    302,
                    f'{usuario.email} deveria ser redirecionado em {url}',
                )
                self.assertEqual(resp.url, destino)

        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)

    def test_usuario_sem_perfil_admin_nao_executa_acao_do_painel(self):
        self.client.force_login(self.aluno_a_user)
        response = self.client.post(
            reverse('portaria:painel_administrativo'),
            {'acao_painel': 'criar_grupo', 'nome': 'PerfilInvasor'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('portaria:meus_dados'))
        self.assertFalse(Group.objects.filter(name='PerfilInvasor').exists())

    def test_texto_enviado_pelo_usuario_e_escapado_na_tela(self):
        self.pessoa_a.nome = '<script>alert("xss")</script>'
        self.pessoa_a.save(update_fields=['nome'])

        self.client.force_login(self.aluno_a_user)
        response = self.client.get(reverse('portaria:meus_dados'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            '&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;',
            html=False,
        )
        self.assertNotContains(response, '<script>alert("xss")</script>')

        Group.objects.create(name='<img src=x onerror=alert(1)>')
        self.client.force_login(self.admin)
        response_painel = self.client.get(reverse('portaria:painel_administrativo'))
        self.assertEqual(response_painel.status_code, 200)
        self.assertContains(
            response_painel,
            '&lt;img src=x onerror=alert(1)&gt;',
            html=False,
        )
        self.assertNotContains(response_painel, '<img src=x onerror=alert(1)>')

    def test_erro_interno_da_api_nao_expoe_detalhe_tecnico(self):
        self.client.force_login(self.porteiro)
        with patch(
            'portaria.views.identificar_rosto',
            side_effect=RuntimeError('segredo-interno-nao-pode-vazar'),
        ):
            response = self.client.post(
                reverse('portaria:api_identificar_rosto'),
                data=json.dumps({'imagem': '', 'sentido': 'ENTRADA'}),
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            response.json(),
            {'ok': False, 'erro': 'Erro interno. Tente novamente.'},
        )
        self.assertNotIn('segredo-interno-nao-pode-vazar', response.content.decode())

    def test_servico_facial_nao_expoe_detalhe_interno(self):
        with patch(
            'portaria.services.facial._get_deepface',
            side_effect=RuntimeError('token-biometrico-secreto'),
        ):
            encoding, erro = extrair_encoding_imagem('foto-inexistente.jpg')

        self.assertIsNone(encoding)
        self.assertIn('Não foi possível processar a imagem', erro)
        self.assertNotIn('token-biometrico-secreto', erro)

    def test_exportacao_csv_neutraliza_formulas(self):
        self.pessoa_a.nome = '=1+1'
        self.pessoa_a.save(update_fields=['nome'])

        self.client.force_login(self.admin)
        response = self.client.get(reverse('portaria:exportar_historico_csv'))
        conteudo = response.content.decode('utf-8')

        self.assertIn("'=1+1", conteudo)
        self.assertNotIn(';=1+1;', conteudo)

@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class CodigoBarrasEEmailUnicoTests(TestCase):
    def setUp(self):
        (
            self.admin_group,
            self.porteiro_group,
            self.funcionario_group,
            self.aluno_group,
        ) = configurar_grupos_padrao()
        User = get_user_model()
        self.admin = User.objects.create_user(
            username='diretor@ifnmg.edu.br',
            email='diretor@ifnmg.edu.br',
            password='diretor123',
            is_staff=True,
            is_superuser=True,
        )
        self.admin.groups.add(self.admin_group)
        self.porteiro = User.objects.create_user(
            username='porteiro@ifnmg.edu.br',
            email='porteiro@ifnmg.edu.br',
            password='porteiro123',
        )
        self.porteiro.groups.add(self.porteiro_group)
        self.aluno_user = User.objects.create_user(
            username='aluno@ifnmg.edu.br',
            email='aluno@ifnmg.edu.br',
            password='aluno123',
        )
        self.aluno_user.groups.add(self.aluno_group)

    def test_dois_alunos_recebem_codigos_diferentes(self):
        p1 = Pessoa.objects.create(
            nome='Aluno 1', tipo=TipoPessoa.ALUNO, matricula='MAT001'
        )
        p2 = Pessoa.objects.create(
            nome='Aluno 2', tipo=TipoPessoa.ALUNO, matricula='MAT002'
        )
        self.assertTrue(p1.codigo_barras)
        self.assertTrue(p2.codigo_barras)
        self.assertNotEqual(p1.codigo_barras, p2.codigo_barras)
        self.assertEqual(p1.codigo_barras, 'MAT001')

    def test_leitura_codigo_barras_abre_aluno_certo(self):
        pessoa = Pessoa.objects.create(
            nome='Aluno Barcode', tipo=TipoPessoa.ALUNO, matricula='BAR001'
        )
        self.client.force_login(self.porteiro)
        resp = self.client.post(
            reverse('portaria:api_buscar_codigo_barras'),
            data=json.dumps({'codigo': 'BAR001', 'sentido': 'ENTRADA'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['pessoa']['id'], pessoa.id)
        self.assertEqual(data['pessoa']['nome'], 'Aluno Barcode')
        self.assertTrue(
            LogConsultaBiometrica.objects.filter(
                usuario=self.porteiro,
                acao='LEITURA_CODIGO_BARRAS',
                pessoa=pessoa,
            ).exists()
        )

    def test_codigo_barras_nao_encontrado_retorna_aviso_claro(self):
        self.client.force_login(self.porteiro)
        resp = self.client.post(
            reverse('portaria:api_buscar_codigo_barras'),
            data=json.dumps({'codigo': 'NAO-EXISTE', 'sentido': 'ENTRADA'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 404)
        data = resp.json()
        self.assertFalse(data['ok'])
        self.assertIn('não encontrado', data['erro'].lower())
        self.assertNotIn('Traceback', data['erro'])
        self.assertTrue(
            LogConsultaBiometrica.objects.filter(
                usuario=self.porteiro,
                acao='LEITURA_CODIGO_BARRAS',
                pessoa__isnull=True,
            ).exists()
        )

    @patch('portaria.forms.validar_rosto_unico', return_value=(True, ''))
    def test_cadastro_com_email_existente_falha_mesmo_maiusculas(self, _mock):
        User = get_user_model()
        User.objects.create_user(
            username='existente@ifnmg.edu.br',
            email='existente@ifnmg.edu.br',
            password='SenhaForte123!',
        )
        response = self.client.post(
            reverse('cadastro'),
            {
                'nome': 'Duplicado',
                'email': 'EXISTENTE@IFNMG.EDU.BR',
                'matricula': '',
                'senha': 'SenhaForte123!',
                'confirmar_senha': 'SenhaForte123!',
                'foto': imagem_teste('dup.png'),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Já existe uma conta cadastrada com este e-mail')

    def test_aluno_nao_pode_trocar_proprio_email_e_diretor_consegue(self):
        User = get_user_model()
        alvo = User.objects.create_user(
            username='alvo@ifnmg.edu.br',
            email='alvo@ifnmg.edu.br',
            password='alvo123',
        )

        # Aluno não acessa admin (bloqueado pelo middleware).
        self.client.force_login(self.aluno_user)
        resp_aluno = self.client.post(
            reverse('admin:auth_user_change', args=[alvo.id]),
            {
                'username': alvo.username,
                'email': 'novo@ifnmg.edu.br',
                'first_name': '',
                'last_name': '',
                'is_active': 'on',
                'is_staff': '',
                'is_superuser': '',
                'groups': [],
                'user_permissions': [],
                'date_joined_0': '2026-01-01',
                'date_joined_1': '00:00:00',
                'initial-date_joined_0': '2026-01-01',
                'initial-date_joined_1': '00:00:00',
            },
        )
        self.assertEqual(resp_aluno.status_code, 302)
        self.assertEqual(resp_aluno.url, reverse('portaria:meus_dados'))
        alvo.refresh_from_db()
        self.assertEqual(alvo.email, 'alvo@ifnmg.edu.br')

        # Diretor/admin consegue alterar pelo admin.
        self.client.force_login(self.admin)
        change_url = reverse('admin:auth_user_change', args=[alvo.id])
        get_resp = self.client.get(change_url)
        self.assertEqual(get_resp.status_code, 200)
        post_data = {
            k: ('' if v is None else v)
            for k, v in get_resp.context['adminform'].form.initial.items()
        }
        post_data.update({
            'username': alvo.username,
            'email': 'novo@ifnmg.edu.br',
            'first_name': '',
            'last_name': '',
            'is_active': 'on',
            'date_joined_0': '2026-01-01',
            'date_joined_1': '00:00:00',
            'groups': [],
            'user_permissions': [],
            '_save': 'Salvar',
        })
        # Inclui management form de inlines, se houver.
        for inline in get_resp.context.get('inline_admin_formsets', []):
            prefix = inline.formset.management_form.prefix
            post_data[prefix + '-TOTAL_FORMS'] = inline.formset.management_form['TOTAL_FORMS'].value()
            post_data[prefix + '-INITIAL_FORMS'] = inline.formset.management_form['INITIAL_FORMS'].value()
            post_data[prefix + '-MIN_NUM_FORMS'] = inline.formset.management_form['MIN_NUM_FORMS'].value()
            post_data[prefix + '-MAX_NUM_FORMS'] = inline.formset.management_form['MAX_NUM_FORMS'].value()

        resp_admin = self.client.post(change_url, post_data)
        self.assertIn(resp_admin.status_code, (302, 200))
        alvo.refresh_from_db()
        self.assertEqual(alvo.email, 'novo@ifnmg.edu.br')

    def test_comando_gera_codigos_para_existentes_sem_alterar_atuais(self):
        p1 = Pessoa.objects.create(nome='Sem Codigo', tipo=TipoPessoa.ALUNO, matricula='CMD001')
        # Simula legado sem código.
        Pessoa.objects.filter(pk=p1.pk).update(codigo_barras=None)
        p1.refresh_from_db()
        self.assertIsNone(p1.codigo_barras)

        p2 = Pessoa.objects.create(nome='Com Codigo', tipo=TipoPessoa.ALUNO, matricula='CMD002')
        codigo_original = p2.codigo_barras

        out = StringIO()
        call_command('gerar_codigos_barras', stdout=out)

        p1.refresh_from_db()
        p2.refresh_from_db()
        self.assertEqual(p1.codigo_barras, 'CMD001')
        self.assertEqual(p2.codigo_barras, codigo_original)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AcessoNegadoRedirecionamentoTests(TestCase):
    def setUp(self):
        (
            self.admin_group,
            self.porteiro_group,
            self.funcionario_group,
            self.aluno_group,
        ) = configurar_grupos_padrao()
        User = get_user_model()
        self.admin = User.objects.create_user(
            username='diretor@ifnmg.edu.br', email='diretor@ifnmg.edu.br',
            password='diretor123', is_staff=True, is_superuser=True,
        )
        self.admin.groups.add(self.admin_group)
        self.porteiro = User.objects.create_user(
            username='porteiro@ifnmg.edu.br', email='porteiro@ifnmg.edu.br', password='porteiro123'
        )
        self.porteiro.groups.add(self.porteiro_group)
        self.aluno_a = User.objects.create_user(
            username='alunoa@ifnmg.edu.br', email='alunoa@ifnmg.edu.br', password='aluno123'
        )
        self.aluno_a.groups.add(self.aluno_group)
        self.aluno_b = User.objects.create_user(
            username='alunob@ifnmg.edu.br', email='alunob@ifnmg.edu.br', password='aluno123'
        )
        self.aluno_b.groups.add(self.aluno_group)
        self.pessoa_b = Pessoa.objects.create(
            nome='Aluno B', tipo=TipoPessoa.ALUNO, matricula='B001', usuario=self.aluno_b
        )

    def test_aluno_url_de_outro_redireciona_com_aviso(self):
        self.client.force_login(self.aluno_a)
        resp = self.client.get(
            reverse('portaria:foto_pessoa', args=[self.pessoa_b.id]), follow=True
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Você não tem acesso a essa área.')
        self.assertEqual(resp.request['PATH_INFO'], reverse('portaria:meus_dados'))

    def test_aluno_admin_ou_portaria_redireciona_para_meus_dados(self):
        self.client.force_login(self.aluno_a)
        for url in ('/admin/', reverse('portaria:tela_portaria')):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, url)
            self.assertEqual(resp.url, reverse('portaria:meus_dados'))

    def test_porteiro_admin_redireciona_para_portaria(self):
        self.client.force_login(self.porteiro)
        resp = self.client.get('/admin/', follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Você não tem acesso a essa área.')
        self.assertEqual(resp.request['PATH_INFO'], reverse('portaria:tela_portaria'))

    def test_sem_login_area_restrita_vai_para_login(self):
        resp = self.client.get(reverse('portaria:tela_portaria'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse('login'), resp.url)

    def test_tentativa_negada_aparece_no_log(self):
        self.client.force_login(self.aluno_a)
        with self.assertLogs('portaria.security', level='WARNING') as cm:
            self.client.get('/admin/')
        self.assertTrue(any('Acesso negado' in msg and '/admin/' in msg for msg in cm.output))

from datetime import date, time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from portaria.models import (
    DecisaoPorteiro,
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
)
from portaria.permissions import (
    GRUPO_ADMINISTRADOR,
    GRUPO_ALUNO,
    GRUPO_FUNCIONARIO,
    GRUPO_PORTEIRO,
    configurar_grupos_padrao,
)


class Command(BaseCommand):
    help = 'Popula o banco com dados iniciais realistas (IFNMG Campus Pirapora) para demonstração.'

    def handle(self, *args, **options):
        admin_group, porteiro_group, funcionario_group, aluno_group = configurar_grupos_padrao()
        User = get_user_model()

        admin_user, created = User.objects.get_or_create(
            username='admin',
            defaults={
                'first_name': 'Administrador',
                'last_name': 'IFNMG',
                'email': 'admin@ifnmg.edu.br',
                'is_staff': True,
                'is_superuser': True,
            },
        )
        if created:
            admin_user.set_password('admin123')
            admin_user.save()
        elif admin_user.email != 'admin@ifnmg.edu.br':
            admin_user.email = 'admin@ifnmg.edu.br'
            admin_user.save(update_fields=['email'])
        admin_user.groups.add(admin_group)

        porteiro_user, created = User.objects.get_or_create(
            username='porteiro',
            defaults={
                'first_name': 'João',
                'last_name': 'Porteiro',
                'email': 'porteiro@ifnmg.edu.br',
                'is_staff': False,
                'is_superuser': False,
            },
        )
        if created:
            porteiro_user.set_password('porteiro123')
            porteiro_user.save()
        elif porteiro_user.email != 'porteiro@ifnmg.edu.br':
            porteiro_user.email = 'porteiro@ifnmg.edu.br'
            porteiro_user.save(update_fields=['email'])
        porteiro_user.groups.add(porteiro_group)

        regras_seed = [
            {
                'nome': 'Técnico Integrado - Matutino',
                'tipo_pessoa': TipoPessoa.ALUNO,
                'modalidade': Modalidade.INTEGRADO,
                'turno': Turno.MATUTINO,
                'horario_entrada_inicio': time(6, 40),
                'horario_entrada_limite': time(7, 15),
                'horario_saida_inicio': time(11, 30),
                'horario_saida_fim': time(12, 30),
                'tolerancia_minutos': 10,
            },
            {
                'nome': 'Técnico Integrado - Vespertino',
                'tipo_pessoa': TipoPessoa.ALUNO,
                'modalidade': Modalidade.INTEGRADO,
                'turno': Turno.VESPERTINO,
                'horario_entrada_inicio': time(12, 40),
                'horario_entrada_limite': time(13, 15),
                'horario_saida_inicio': time(17, 15),
                'horario_saida_fim': time(18, 10),
                'tolerancia_minutos': 10,
            },
            {
                'nome': 'Técnico Integrado - Integral',
                'tipo_pessoa': TipoPessoa.ALUNO,
                'modalidade': Modalidade.INTEGRADO,
                'turno': Turno.INTEGRAL,
                'horario_entrada_inicio': time(6, 40),
                'horario_entrada_limite': time(7, 15),
                'horario_saida_inicio': time(16, 40),
                'horario_saida_fim': time(17, 45),
                'tolerancia_minutos': 10,
            },
            {
                'nome': 'Técnico Subsequente - Noturno',
                'tipo_pessoa': TipoPessoa.ALUNO,
                'modalidade': Modalidade.SUBSEQUENTE,
                'turno': Turno.NOTURNO,
                'horario_entrada_inicio': time(18, 30),
                'horario_entrada_limite': time(19, 10),
                'horario_saida_inicio': time(22, 0),
                'horario_saida_fim': time(22, 45),
                'tolerancia_minutos': 10,
            },
            {
                'nome': 'Ensino Superior - Noturno',
                'tipo_pessoa': TipoPessoa.ALUNO,
                'modalidade': Modalidade.SUPERIOR,
                'turno': Turno.NOTURNO,
                'horario_entrada_inicio': time(18, 30),
                'horario_entrada_limite': time(19, 15),
                'horario_saida_inicio': time(22, 10),
                'horario_saida_fim': time(23, 0),
                'tolerancia_minutos': 15,
            },
            {
                'nome': 'Ensino Superior - Matutino',
                'tipo_pessoa': TipoPessoa.ALUNO,
                'modalidade': Modalidade.SUPERIOR,
                'turno': Turno.MATUTINO,
                'horario_entrada_inicio': time(7, 0),
                'horario_entrada_limite': time(7, 30),
                'horario_saida_inicio': time(11, 30),
                'horario_saida_fim': time(12, 30),
                'tolerancia_minutos': 15,
            },
            {
                'nome': 'Servidor - Horário Comercial',
                'tipo_pessoa': TipoPessoa.SERVIDOR,
                'modalidade': Modalidade.NAO_APLICAVEL,
                'turno': Turno.COMERCIAL,
                'horario_entrada_inicio': time(6, 30),
                'horario_entrada_limite': time(8, 30),
                'horario_saida_inicio': time(17, 0),
                'horario_saida_fim': time(22, 45),
                'tolerancia_minutos': 15,
            },
            {
                'nome': 'Terceirizado - Apoio Campus',
                'tipo_pessoa': TipoPessoa.TERCEIRIZADO,
                'modalidade': Modalidade.NAO_APLICAVEL,
                'turno': Turno.COMERCIAL,
                'horario_entrada_inicio': time(6, 0),
                'horario_entrada_limite': time(7, 30),
                'horario_saida_inicio': time(16, 30),
                'horario_saida_fim': time(22, 30),
                'tolerancia_minutos': 15,
            },
        ]

        for r in regras_seed:
            RegraAcesso.objects.get_or_create(
                tipo_pessoa=r['tipo_pessoa'],
                modalidade=r['modalidade'],
                turno=r['turno'],
                defaults=r,
            )

        pessoas_seed = [
            {
                'matricula': '2025101001',
                'email': 'aluno1@aluno.ifnmg.edu.br',
                'nome': 'Lucas Ferreira Silva',
                'tipo': TipoPessoa.ALUNO,
                'documento': 'MG-21.111.001',
                'curso': 'Técnico em Informática',
                'modalidade': Modalidade.INTEGRADO,
                'turno': Turno.MATUTINO,
                'data_nascimento': date(2010, 5, 14),
                'consentimento_biometrico': True,
                'responsavel': {
                    'nome': 'Maria Ferreira Silva',
                    'telefone': '5538999991111',
                    'vinculo': 'Mãe',
                    'consentimento_lgpd': True,
                },
            },
            {
                'matricula': '2025102002',
                'email': 'aluno2@aluno.ifnmg.edu.br',
                'nome': 'Ana Beatriz Santos',
                'tipo': TipoPessoa.ALUNO,
                'documento': 'MG-22.222.002',
                'curso': 'Técnico em Administração',
                'modalidade': Modalidade.INTEGRADO,
                'turno': Turno.VESPERTINO,
                'data_nascimento': date(2011, 8, 22),
                'consentimento_biometrico': True,
                'responsavel': {
                    'nome': 'Carlos Eduardo Santos',
                    'telefone': '5538999992222',
                    'vinculo': 'Pai',
                    'consentimento_lgpd': True,
                },
            },
            {
                'matricula': '2024203003',
                'email': 'rafael.costa@aluno.ifnmg.edu.br',
                'nome': 'Rafael Oliveira Costa',
                'tipo': TipoPessoa.ALUNO,
                'documento': 'MG-19.333.003',
                'curso': 'Bacharelado em Sistemas de Informação',
                'modalidade': Modalidade.SUPERIOR,
                'turno': Turno.NOTURNO,
                'data_nascimento': date(2003, 3, 10),
                'consentimento_biometrico': True,
            },
            {
                'matricula': '2025304004',
                'email': 'juliana.rocha@aluno.ifnmg.edu.br',
                'nome': 'Juliana Mendes Rocha',
                'tipo': TipoPessoa.ALUNO,
                'documento': 'MG-18.444.004',
                'curso': 'Técnico em Eletrotécnica',
                'modalidade': Modalidade.SUBSEQUENTE,
                'turno': Turno.NOTURNO,
                'data_nascimento': date(2001, 11, 2),
                'consentimento_biometrico': True,
            },
            {
                'matricula': 'SIAPE189045',
                'email': 'professor@ifnmg.edu.br',
                'nome': 'Prof. Marcos Vinícius Almeida',
                'tipo': TipoPessoa.SERVIDOR,
                'documento': 'MG-12.555.005',
                'curso': 'Coordenação de Tecnologia da Informação',
                'modalidade': Modalidade.NAO_APLICAVEL,
                'turno': Turno.COMERCIAL,
                'data_nascimento': date(1984, 7, 19),
                'consentimento_biometrico': True,
                'veiculo': {'placa': 'ABC1D23', 'modelo': 'Fiat Argo 1.3', 'cor': 'Branco'},
            },
            {
                'matricula': 'TERC012',
                'nome': 'José Antônio Pereira',
                'tipo': TipoPessoa.TERCEIRIZADO,
                'documento': 'MG-10.666.006',
                'curso': 'Apoio e Manutenção Predial',
                'modalidade': Modalidade.NAO_APLICAVEL,
                'turno': Turno.COMERCIAL,
                'data_nascimento': date(1979, 2, 28),
                'consentimento_biometrico': True,
            },
            {
                'matricula': 'VIS-0001',
                'nome': 'Roberto Lima Souza',
                'tipo': TipoPessoa.VISITANTE,
                'documento': 'MG-14.555.222',
                'curso': 'Visitante Externo',
                'modalidade': Modalidade.NAO_APLICAVEL,
                'turno': Turno.NAO_APLICAVEL,
                'data_nascimento': date(1988, 9, 5),
                'consentimento_biometrico': False,
                'veiculo': {'placa': 'QWE4R56', 'modelo': 'VW Gol 1.6', 'cor': 'Prata'},
            },
        ]

        criadas = {}
        for item in pessoas_seed:
            dados = dict(item)
            resp_data = dados.pop('responsavel', None)
            veic_data = dados.pop('veiculo', None)
            pessoa, _ = Pessoa.objects.get_or_create(matricula=dados['matricula'], defaults=dados)
            if dados.get('email') and not pessoa.email:
                pessoa.email = dados['email']
                pessoa.save(update_fields=['email'])
            criadas[dados['matricula']] = pessoa

            if resp_data:
                Responsavel.objects.get_or_create(
                    aluno=pessoa,
                    telefone=resp_data['telefone'],
                    defaults=resp_data,
                )
            if veic_data:
                Veiculo.objects.get_or_create(
                    placa=veic_data['placa'],
                    defaults={**veic_data, 'dono': pessoa},
                )

        def garantir_usuario(
            email,
            senha,
            first_name,
            last_name,
            grupos,
            pessoa=None,
            is_staff=False,
            is_superuser=False,
        ):
            usuario = (
                User.objects.filter(Q(username__iexact=email) | Q(email__iexact=email))
                .order_by('id')
                .first()
            )
            criado = False
            if usuario is None:
                usuario = User.objects.create_user(
                    username=email,
                    email=email,
                    password=senha,
                    first_name=first_name,
                    last_name=last_name,
                )
                criado = True
            else:
                # Mantém os dados de demonstração coerentes sem duplicar contas.
                usuario.email = email
                usuario.first_name = first_name
                usuario.last_name = last_name
                usuario.save(update_fields=['email', 'first_name', 'last_name'])

            usuario.groups.set(grupos)
            usuario.is_staff = is_staff
            usuario.is_superuser = is_superuser
            usuario.save(update_fields=['is_staff', 'is_superuser'])

            if pessoa is not None:
                pessoa.usuario = usuario
                if not pessoa.email:
                    pessoa.email = email
                pessoa.save(update_fields=['usuario', 'email'])
            return usuario, criado

        garantir_usuario(
            'diretor@ifnmg.edu.br',
            'diretor123',
            'Diretor',
            'Geral',
            [admin_group],
            is_staff=True,
            is_superuser=True,
        )
        garantir_usuario(
            'professor@ifnmg.edu.br',
            'professor123',
            'Marcos Vinícius',
            'Almeida',
            [funcionario_group],
            pessoa=criadas['SIAPE189045'],
        )
        garantir_usuario(
            'aluno1@aluno.ifnmg.edu.br',
            'aluno123',
            'Lucas Ferreira',
            'Silva',
            [aluno_group],
            pessoa=criadas['2025101001'],
        )
        garantir_usuario(
            'aluno2@aluno.ifnmg.edu.br',
            'aluno123',
            'Ana Beatriz',
            'Santos',
            [aluno_group],
            pessoa=criadas['2025102002'],
        )

        if not RegistroAcesso.objects.exists():
            agora = timezone.now()
            lucas = criadas['2025101001']
            ana = criadas['2025102002']
            marcos = criadas['SIAPE189045']
            roberto = criadas['VIS-0001']
            veic_marcos = Veiculo.objects.filter(placa='ABC1D23').first()
            veic_roberto = Veiculo.objects.filter(placa='QWE4R56').first()

            RegistroAcesso.objects.create(
                pessoa=lucas,
                sentido=SentidoAcesso.ENTRADA,
                data_hora=agora - timedelta(hours=3),
                metodo=MetodoAcesso.FACIAL,
                decisao=DecisaoPorteiro.LIBERADO,
                porteiro=porteiro_user,
                atraso=False,
                observacao='Entrada regular no turno matutino.',
            )
            RegistroAcesso.objects.create(
                pessoa=ana,
                sentido=SentidoAcesso.ENTRADA,
                data_hora=agora - timedelta(hours=2),
                metodo=MetodoAcesso.MANUAL,
                decisao=DecisaoPorteiro.LIBERADO,
                porteiro=porteiro_user,
                atraso=True,
                fora_do_horario=True,
                observacao='Entrada após o limite do turno (busca manual).',
            )
            RegistroAcesso.objects.create(
                pessoa=marcos,
                veiculo=veic_marcos,
                sentido=SentidoAcesso.ENTRADA,
                data_hora=agora - timedelta(hours=1, minutes=30),
                metodo=MetodoAcesso.FACIAL,
                decisao=DecisaoPorteiro.LIBERADO,
                porteiro=porteiro_user,
            )
            RegistroAcesso.objects.create(
                pessoa=roberto,
                veiculo=veic_roberto,
                sentido=SentidoAcesso.ENTRADA,
                data_hora=agora - timedelta(minutes=45),
                metodo=MetodoAcesso.MANUAL,
                decisao=DecisaoPorteiro.LIBERADO,
                porteiro=porteiro_user,
                destino='Direção-Geral / Protocolo',
                observacao='Entrega de documentação licitatória.',
            )

            SolicitacaoSaida.objects.create(
                aluno=lucas,
                responsavel=lucas.responsavel_principal(),
                porteiro=porteiro_user,
                motivo='Consulta odontológica agendada',
                status=StatusSolicitacao.AUTORIZADA,
                data_hora_resposta=agora - timedelta(minutes=25),
                resposta_bruta='AUTORIZAR (demo seed)',
            )

        self.stdout.write(self.style.SUCCESS('Dados de demonstração criados/verificados com sucesso!'))
        self.stdout.write(
            f'  Grupos: {GRUPO_ADMINISTRADOR}, {GRUPO_PORTEIRO}, {GRUPO_FUNCIONARIO}, {GRUPO_ALUNO}'
        )
        self.stdout.write('  Contas de demonstração (login por e-mail):')
        self.stdout.write('    diretor@ifnmg.edu.br        / diretor123')
        self.stdout.write('    porteiro@ifnmg.edu.br       / porteiro123')
        self.stdout.write('    professor@ifnmg.edu.br      / professor123')
        self.stdout.write('    aluno1@aluno.ifnmg.edu.br   / aluno123')
        self.stdout.write('    aluno2@aluno.ifnmg.edu.br   / aluno123')
        self.stdout.write('    admin@ifnmg.edu.br          / admin123 (legado)')

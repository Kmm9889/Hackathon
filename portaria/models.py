import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


def normalizar_telefone(telefone: str) -> str:
    """Normaliza telefone para dígitos no formato internacional brasileiro (ex: 5538999990000)."""
    digitos = re.sub(r'\D', '', telefone or '')
    if not digitos:
        return ''
    if len(digitos) in (10, 11):
        digitos = f'55{digitos}'
    return digitos


def _variantes_telefone_br(digitos: str) -> set[str]:
    """Gera variantes equivalentes com e sem o 9º dígito para números brasileiros."""
    if not digitos:
        return set()
    variantes = {digitos}
    if digitos.startswith('55'):
        sem_ddi = digitos[2:]
        if len(sem_ddi) == 11 and sem_ddi[2] == '9':
            variantes.add(f'55{sem_ddi[:2]}{sem_ddi[3:]}')
        elif len(sem_ddi) == 10:
            variantes.add(f'55{sem_ddi[:2]}9{sem_ddi[2:]}')
    return variantes


def telefones_equivalentes(tel_a: str, tel_b: str) -> bool:
    """Compara dois telefones considerando normalização e variação do 9º dígito no WhatsApp."""
    norm_a = normalizar_telefone(tel_a)
    norm_b = normalizar_telefone(tel_b)
    if not norm_a or not norm_b:
        return False
    return bool(_variantes_telefone_br(norm_a) & _variantes_telefone_br(norm_b))


class TipoPessoa(models.TextChoices):
    ALUNO = 'ALUNO', 'Aluno'
    SERVIDOR = 'SERVIDOR', 'Servidor'
    TERCEIRIZADO = 'TERCEIRIZADO', 'Terceirizado'
    VISITANTE = 'VISITANTE', 'Visitante'


class Turno(models.TextChoices):
    MATUTINO = 'MATUTINO', 'Matutino'
    VESPERTINO = 'VESPERTINO', 'Vespertino'
    NOTURNO = 'NOTURNO', 'Noturno'
    INTEGRAL = 'INTEGRAL', 'Integral'
    COMERCIAL = 'COMERCIAL', 'Comercial'
    NAO_APLICAVEL = 'NAO_APLICAVEL', 'Não aplicável'


class Modalidade(models.TextChoices):
    INTEGRADO = 'INTEGRADO', 'Técnico Integrado'
    SUBSEQUENTE = 'SUBSEQUENTE', 'Técnico Subsequente'
    SUPERIOR = 'SUPERIOR', 'Superior'
    POS_GRADUACAO = 'POS_GRADUACAO', 'Pós-graduação'
    FIC = 'FIC', 'Formação Inicial e Continuada'
    NAO_APLICAVEL = 'NAO_APLICAVEL', 'Não aplicável'


class SentidoAcesso(models.TextChoices):
    ENTRADA = 'ENTRADA', 'Entrada'
    SAIDA = 'SAIDA', 'Saída'


class MetodoAcesso(models.TextChoices):
    FACIAL = 'FACIAL', 'Reconhecimento Facial'
    MANUAL = 'MANUAL', 'Busca Manual'


class DecisaoPorteiro(models.TextChoices):
    LIBERADO = 'LIBERADO', 'Liberado'
    NEGADO = 'NEGADO', 'Negado'


class StatusSolicitacao(models.TextChoices):
    PENDENTE = 'PENDENTE', 'Pendente'
    AUTORIZADA = 'AUTORIZADA', 'Autorizada'
    NEGADA = 'NEGADA', 'Negada'
    EXPIRADA = 'EXPIRADA', 'Expirada'


class RegraAcesso(models.Model):
    nome = models.CharField(max_length=120)
    tipo_pessoa = models.CharField(
        max_length=20,
        choices=TipoPessoa.choices,
        default=TipoPessoa.ALUNO,
    )
    modalidade = models.CharField(
        max_length=20,
        choices=Modalidade.choices,
        default=Modalidade.INTEGRADO,
    )
    turno = models.CharField(
        max_length=20,
        choices=Turno.choices,
        default=Turno.MATUTINO,
    )
    horario_entrada_inicio = models.TimeField(
        verbose_name='Início permitido para entrada',
    )
    horario_entrada_limite = models.TimeField(
        verbose_name='Horário limite sem atraso',
    )
    horario_saida_inicio = models.TimeField(
        verbose_name='Início normal de saída',
    )
    horario_saida_fim = models.TimeField(
        verbose_name='Fim permitido para saída',
    )
    tolerancia_minutos = models.PositiveIntegerField(
        default=10,
        verbose_name='Tolerância para atraso (min)',
    )
    ativo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Regra de Acesso'
        verbose_name_plural = 'Regras de Acesso'
        ordering = ['tipo_pessoa', 'modalidade', 'turno']

    def __str__(self):
        return f'{self.nome} ({self.get_turno_display()})'

    @classmethod
    def obter_regra(cls, pessoa: 'Pessoa'):
        """Busca a regra mais específica ativa para o perfil da pessoa."""
        qs = cls.objects.filter(ativo=True, tipo_pessoa=pessoa.tipo)
        regra = qs.filter(modalidade=pessoa.modalidade, turno=pessoa.turno).first()
        if regra:
            return regra
        regra = qs.filter(modalidade=Modalidade.NAO_APLICAVEL, turno=pessoa.turno).first()
        if regra:
            return regra
        return qs.filter(modalidade=Modalidade.NAO_APLICAVEL, turno=Turno.NAO_APLICAVEL).first()


class Pessoa(models.Model):
    nome = models.CharField(max_length=150)
    tipo = models.CharField(
        max_length=20,
        choices=TipoPessoa.choices,
        default=TipoPessoa.ALUNO,
        db_index=True,
    )
    matricula = models.CharField(
        max_length=40,
        unique=True,
        null=True,
        blank=True,
        verbose_name='Matrícula / SIAPE',
    )
    codigo_barras = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        editable=False,
        verbose_name='Código de barras',
        help_text='Gerado automaticamente. Matrícula, quando existir, ou código único do sistema.',
    )
    email = models.EmailField(
        unique=True,
        null=True,
        blank=True,
        verbose_name='E-mail institucional',
    )
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pessoa',
        verbose_name='Usuário vinculado',
    )
    documento = models.CharField(
        max_length=40,
        blank=True,
        verbose_name='Documento (RG/CPF)',
    )
    curso = models.CharField(max_length=120, blank=True, verbose_name='Curso / Setor')
    turno = models.CharField(
        max_length=20,
        choices=Turno.choices,
        default=Turno.NAO_APLICAVEL,
        blank=True,
    )
    modalidade = models.CharField(
        max_length=20,
        choices=Modalidade.choices,
        default=Modalidade.NAO_APLICAVEL,
        blank=True,
    )
    data_nascimento = models.DateField(null=True, blank=True, verbose_name='Data de nascimento')
    foto = models.ImageField(
        upload_to='pessoas/fotos/',
        null=True,
        blank=True,
        help_text='Obrigatória no cadastro. Envie uma foto nítida, de frente, com apenas um rosto.',
    )
    encoding_facial = models.JSONField(null=True, blank=True, verbose_name='Encoding facial (biometria)')
    encoding_modelo = models.CharField(max_length=60, blank=True)
    consentimento_biometrico = models.BooleanField(
        default=False,
        verbose_name='Consentimento biométrico (LGPD)',
    )
    data_consentimento = models.DateTimeField(null=True, blank=True)
    ativo = models.BooleanField(default=True, db_index=True)
    observacoes = models.TextField(blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Pessoa'
        verbose_name_plural = 'Pessoas'
        ordering = ['nome']

    def __str__(self):
        identificador = self.matricula or self.documento or 'S/ID'
        return f'{self.nome} ({self.get_tipo_display()} - {identificador})'

    @property
    def idade(self) -> int | None:
        if not self.data_nascimento:
            return None
        hoje = timezone.localdate()
        ajuste = (hoje.month, hoje.day) < (self.data_nascimento.month, self.data_nascimento.day)
        return hoje.year - self.data_nascimento.year - int(ajuste)

    @property
    def menor_de_idade(self) -> bool:
        idade = self.idade
        return idade is not None and idade < 18

    def responsavel_principal(self):
        return self.responsaveis.order_by('-principal', 'id').first()

    def tem_consentimento_valido(self) -> bool:
        if not self.consentimento_biometrico:
            return False
        if self.menor_de_idade:
            return self.responsaveis.filter(consentimento_lgpd=True).exists()
        return True

    def clean(self):
        if not self.foto:
            raise ValidationError(
                {'foto': 'A foto do rosto é obrigatória para o cadastro da pessoa.'}
            )
        if self.matricula == '':
            self.matricula = None
        if self.email == '':
            self.email = None
        elif self.email:
            self.email = self.email.strip().lower()

        if self.pk:
            anterior = Pessoa.objects.filter(pk=self.pk).values('codigo_barras').first()
            if anterior and anterior['codigo_barras'] and self.codigo_barras != anterior['codigo_barras']:
                raise ValidationError(
                    {'codigo_barras': 'O código de barras não pode ser alterado após o cadastro.'}
                )

    @staticmethod
    def gerar_codigo_barras(matricula: str | None = None) -> str:
        base = (matricula or '').strip()
        if base:
            return base[:64]
        return f'IFNMG-{secrets.token_hex(6).upper()}'

    def _definir_codigo_barras(self):
        if self.codigo_barras:
            return
        if self.matricula:
            self.codigo_barras = self.matricula.strip()[:64]
            return
        # Gera um código único quando não há matrícula (ex.: visitante).
        for _ in range(20):
            candidato = self.gerar_codigo_barras()
            if not Pessoa.objects.filter(codigo_barras=candidato).exclude(pk=self.pk).exists():
                self.codigo_barras = candidato
                return
        raise ValidationError({'codigo_barras': 'Não foi possível gerar um código de barras único.'})

    def save(self, *args, **kwargs):
        if self.matricula == '':
            self.matricula = None
        if self.email == '':
            self.email = None
        elif self.email:
            self.email = self.email.strip().lower()
        if self.consentimento_biometrico and not self.data_consentimento:
            self.data_consentimento = timezone.now()
        elif not self.consentimento_biometrico:
            self.data_consentimento = None

        if self.pk:
            anterior = Pessoa.objects.filter(pk=self.pk).values('codigo_barras', 'matricula').first()
            if anterior and anterior['codigo_barras']:
                # Código é permanente; não acompanha trocas de matrícula.
                self.codigo_barras = anterior['codigo_barras']

        self._definir_codigo_barras()
        super().save(*args, **kwargs)


class Responsavel(models.Model):
    aluno = models.ForeignKey(
        Pessoa,
        on_delete=models.CASCADE,
        related_name='responsaveis',
        limit_choices_to={'tipo': TipoPessoa.ALUNO},
    )
    nome = models.CharField(max_length=150)
    telefone = models.CharField(
        max_length=25,
        verbose_name='Telefone WhatsApp',
        help_text='Informe com DDD, ex: 38999990000 ou 5538999990000',
    )
    vinculo = models.CharField(
        max_length=40,
        default='Mãe/Pai',
        verbose_name='Vínculo',
    )
    principal = models.BooleanField(default=True, verbose_name='Contato principal')
    consentimento_lgpd = models.BooleanField(
        default=False,
        verbose_name='Consentimento LGPD do responsável',
    )
    data_consentimento = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Responsável'
        verbose_name_plural = 'Responsáveis'
        ordering = ['-principal', 'nome']

    def __str__(self):
        return f'{self.nome} ({self.vinculo} de {self.aluno.nome})'

    def clean(self):
        digitos = normalizar_telefone(self.telefone)
        if len(digitos) < 12:
            raise ValidationError({'telefone': 'Informe um telefone válido com DDD (ex: 38999990000).'})
        self.telefone = digitos

    def save(self, *args, **kwargs):
        self.telefone = normalizar_telefone(self.telefone)
        if self.consentimento_lgpd and not self.data_consentimento:
            self.data_consentimento = timezone.now()
        elif not self.consentimento_lgpd:
            self.data_consentimento = None
        super().save(*args, **kwargs)


class Veiculo(models.Model):
    placa = models.CharField(max_length=12, unique=True)
    modelo = models.CharField(max_length=100)
    cor = models.CharField(max_length=40, blank=True)
    dono = models.ForeignKey(
        Pessoa,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='veiculos',
    )
    ativo = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Veículo'
        verbose_name_plural = 'Veículos'
        ordering = ['placa']

    def __str__(self):
        dono_nome = self.dono.nome if self.dono else 'Sem dono vinculado'
        return f'{self.placa} - {self.modelo} ({dono_nome})'

    def save(self, *args, **kwargs):
        self.placa = re.sub(r'[^A-Z0-9-]', '', (self.placa or '').upper())
        super().save(*args, **kwargs)


class SolicitacaoSaida(models.Model):
    aluno = models.ForeignKey(
        Pessoa,
        on_delete=models.CASCADE,
        related_name='solicitacoes_saida',
    )
    responsavel = models.ForeignKey(
        Responsavel,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='solicitacoes_saida',
    )
    porteiro = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='solicitacoes_registradas',
    )
    motivo = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20,
        choices=StatusSolicitacao.choices,
        default=StatusSolicitacao.PENDENTE,
        db_index=True,
    )
    data_hora_solicitacao = models.DateTimeField(auto_now_add=True)
    data_hora_expiracao = models.DateTimeField()
    data_hora_resposta = models.DateTimeField(null=True, blank=True)
    whatsapp_message_id = models.CharField(max_length=120, blank=True)
    envio_whatsapp_sucesso = models.BooleanField(default=False)
    erro_envio = models.TextField(blank=True)
    resposta_bruta = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Solicitação de Saída'
        verbose_name_plural = 'Solicitações de Saída'
        ordering = ['-data_hora_solicitacao']

    def __str__(self):
        return f'Saída #{self.pk} - {self.aluno.nome} [{self.get_status_display()}]'

    def save(self, *args, **kwargs):
        if not self.data_hora_expiracao:
            minutos = getattr(settings, 'SOLICITACAO_EXPIRACAO_MINUTOS', 10)
            self.data_hora_expiracao = timezone.now() + timedelta(minutes=minutos)
        super().save(*args, **kwargs)

    def verificar_expiracao(self, save: bool = True) -> bool:
        """Expira automaticamente solicitações pendentes após o prazo limite."""
        if self.status == StatusSolicitacao.PENDENTE and timezone.now() >= self.data_hora_expiracao:
            self.status = StatusSolicitacao.EXPIRADA
            self.data_hora_resposta = timezone.now()
            if save:
                self.save(update_fields=['status', 'data_hora_resposta'])
            return True
        return False

    @property
    def segundos_restantes(self) -> int:
        if self.status != StatusSolicitacao.PENDENTE:
            return 0
        delta = (self.data_hora_expiracao - timezone.now()).total_seconds()
        return max(0, int(delta))


class RegistroAcesso(models.Model):
    pessoa = models.ForeignKey(
        Pessoa,
        on_delete=models.PROTECT,
        related_name='registros_acesso',
    )
    veiculo = models.ForeignKey(
        Veiculo,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='registros_acesso',
    )
    sentido = models.CharField(max_length=10, choices=SentidoAcesso.choices)
    data_hora = models.DateTimeField(default=timezone.now, db_index=True)
    metodo = models.CharField(
        max_length=10,
        choices=MetodoAcesso.choices,
        default=MetodoAcesso.FACIAL,
    )
    decisao = models.CharField(
        max_length=10,
        choices=DecisaoPorteiro.choices,
        default=DecisaoPorteiro.LIBERADO,
    )
    porteiro = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='registros_realizados',
    )
    atraso = models.BooleanField(default=False)
    fora_do_horario = models.BooleanField(default=False)
    destino = models.CharField(max_length=150, blank=True)
    observacao = models.TextField(blank=True)
    solicitacao_saida = models.ForeignKey(
        SolicitacaoSaida,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='registros_acesso',
    )

    class Meta:
        verbose_name = 'Registro de Acesso'
        verbose_name_plural = 'Registros de Acesso'
        ordering = ['-data_hora']

    def __str__(self):
        return f'{self.pessoa.nome} - {self.get_sentido_display()} ({self.get_decisao_display()})'


class LogConsultaBiometrica(models.Model):
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='logs_biometricos',
    )
    pessoa = models.ForeignKey(
        Pessoa,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='logs_biometricos',
    )
    acao = models.CharField(max_length=50)
    detalhes = models.CharField(max_length=255, blank=True)
    ip_origem = models.GenericIPAddressField(null=True, blank=True)
    data_hora = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = 'Log de Consulta Biométrica (LGPD)'
        verbose_name_plural = 'Logs de Consultas Biométricas (LGPD)'
        ordering = ['-data_hora']

    def __str__(self):
        user = self.usuario.username if self.usuario else 'sistema'
        return f'{self.acao} por {user} em {self.data_hora:%d/%m/%Y %H:%M}'

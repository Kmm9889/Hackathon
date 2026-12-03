import logging

from django import forms
from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.html import format_html
from unfold.admin import ModelAdmin, TabularInline
from unfold.forms import AdminPasswordChangeForm
from unfold.forms import UserChangeForm as UnfoldUserChangeForm
from unfold.forms import UserCreationForm as UnfoldUserCreationForm

logger = logging.getLogger('portaria.security')

from portaria.forms import PessoaAdminForm
from portaria.models import (
    LogConsultaBiometrica,
    Pessoa,
    RegistroAcesso,
    RegraAcesso,
    Responsavel,
    SolicitacaoSaida,
    Veiculo,
)
from portaria.permissions import (
    GRUPO_ADMINISTRADOR,
    contar_administradores_ativos,
    usuario_eh_administrador,
)
from portaria.services.auditoria import registrar_log_biometrico
from portaria.services.facial import gerar_e_salvar_encoding

admin.site.site_header = 'IFNMG Face Access – Administração'
admin.site.site_title = 'IFNMG Face Access – Administração'
admin.site.index_title = 'Gestão de Pessoas, Perfis, Regras e Auditoria LGPD'

User = get_user_model()
try:
    admin.site.unregister(User)
except admin.sites.NotRegistered:
    pass
try:
    admin.site.unregister(Group)
except admin.sites.NotRegistered:
    pass


class UserChangeForm(UnfoldUserChangeForm):
    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        qs = User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email))
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if email and qs.exists():
            raise ValidationError('Já existe uma conta cadastrada com este e-mail.')
        return email


class UserCreationForm(UnfoldUserCreationForm):
    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if email and User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
            raise ValidationError('Já existe uma conta cadastrada com este e-mail.')
        return email


@admin.register(User)
class UserAdmin(BaseUserAdmin, ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm
    list_display = ('email', 'first_name', 'last_name', 'is_staff', 'is_active', 'grupos_resumo')
    search_fields = ('email', 'username', 'first_name', 'last_name')

    @admin.display(description='Perfis')
    def grupos_resumo(self, obj):
        nomes = list(obj.groups.values_list('name', flat=True))
        return ', '.join(nomes) if nomes else 'Sem perfil'

    def save_model(self, request, obj, form, change):
        if obj.email:
            obj.email = obj.email.strip().lower()
        if obj.username and '@' in obj.username:
            obj.username = obj.username.strip().lower()

        email_anterior = None
        if change and obj.pk:
            email_anterior = (
                User.objects.filter(pk=obj.pk).values_list('email', flat=True).first() or ''
            ).lower()

        super().save_model(request, obj, form, change)

        email_novo = (obj.email or '').lower()
        if change and email_anterior is not None and email_anterior != email_novo:
            logger.warning(
                'E-mail de usuário alterado por admin: admin_id=%s alvo_id=%s antes=%s depois=%s',
                request.user.id,
                obj.id,
                email_anterior,
                email_novo,
            )
            registrar_log_biometrico(
                request.user,
                pessoa=None,
                acao='ADMIN_ALTERAR_EMAIL',
                detalhes=(
                    f'E-mail do usuário id={obj.id} alterado de "{email_anterior}" '
                    f'para "{email_novo}".'
                ),
                request=request,
            )

    def save_related(self, request, form, formsets, change):
        """Impede que o último administrador remova o próprio acesso pelo Admin."""
        super().save_related(request, form, formsets, change)
        obj = form.instance
        if change and obj.pk == request.user.pk and not usuario_eh_administrador(obj):
            if contar_administradores_ativos() == 0:
                admin_group, _ = Group.objects.get_or_create(name=GRUPO_ADMINISTRADOR)
                obj.groups.add(admin_group)
                obj.is_staff = True
                obj.is_active = True
                obj.save(update_fields=['is_staff', 'is_active'])
                self.message_user(
                    request,
                    'Proteção aplicada: o sistema restaurou seu perfil de Administração '
                    'porque você é o último administrador ativo.',
                    level=messages.ERROR,
                )
        # Quem possui o perfil de Administração precisa de acesso ao Django Admin.
        if usuario_eh_administrador(obj) and not obj.is_staff:
            obj.is_staff = True
            obj.save(update_fields=['is_staff'])

    def delete_view(self, request, object_id, extra_context=None):
        obj = self.get_object(request, object_id)
        if (
            obj
            and obj.pk == request.user.pk
            and usuario_eh_administrador(obj)
            and contar_administradores_ativos() <= 1
        ):
            self.message_user(
                request,
                'Você é o último administrador ativo e não pode excluir a própria conta.',
                level=messages.ERROR,
            )
            return HttpResponseRedirect(reverse('admin:auth_user_changelist'))
        return super().delete_view(request, object_id, extra_context)


@admin.register(Group)
class GroupAdmin(BaseGroupAdmin, ModelAdmin):
    list_display = ('name', 'quantidade_permissoes')

    @admin.display(description='Permissões')
    def quantidade_permissoes(self, obj):
        return obj.permissions.count()


class ResponsavelInline(TabularInline):
    model = Responsavel
    extra = 1
    fields = ('nome', 'telefone', 'vinculo', 'principal', 'consentimento_lgpd', 'data_consentimento')
    readonly_fields = ('data_consentimento',)


class VeiculoInline(TabularInline):
    model = Veiculo
    extra = 0
    fields = ('placa', 'modelo', 'cor', 'ativo')


@admin.register(Pessoa)
class PessoaAdmin(ModelAdmin):
    form = PessoaAdminForm
    list_display = (
        'nome',
        'tipo',
        'matricula',
        'email',
        'curso',
        'turno',
        'modalidade',
        'menor_badge',
        'consentimento_biometrico',
        'encoding_status',
        'ativo',
    )
    list_filter = ('tipo', 'turno', 'modalidade', 'ativo', 'consentimento_biometrico')
    search_fields = ('nome', 'matricula', 'email', 'documento', 'curso')
    inlines = [ResponsavelInline, VeiculoInline]
    actions = ['acao_gerar_encodings']
    readonly_fields = (
        'codigo_barras',
        'barcode_preview',
        'preview_foto',
        'encoding_resumo',
        'encoding_modelo',
        'data_consentimento',
        'criado_em',
        'atualizado_em',
    )
    fieldsets = (
        (
            'Identificação',
            {
                'fields': (
                    'nome',
                    'tipo',
                    'matricula',
                    'codigo_barras',
                    'barcode_preview',
                    'email',
                    'usuario',
                    'documento',
                    'data_nascimento',
                    'ativo',
                )
            },
        ),
        (
            'Vínculo Acadêmico / Institucional',
            {
                'fields': ('curso', 'modalidade', 'turno', 'observacoes'),
            },
        ),
        (
            'Biometria Facial e LGPD',
            {
                'fields': (
                    'consentimento_biometrico',
                    'data_consentimento',
                    'foto',
                    'preview_foto',
                    'encoding_resumo',
                    'encoding_modelo',
                ),
            },
        ),
        (
            'Metadados',
            {
                'fields': ('criado_em', 'atualizado_em'),
                'classes': ('collapse',),
            },
        ),
    )

    @admin.display(description='Menor de idade', boolean=True)
    def menor_badge(self, obj: Pessoa):
        return obj.menor_de_idade

    @admin.display(description='Biometria pronta', boolean=True)
    def encoding_status(self, obj: Pessoa):
        return bool(obj.encoding_facial)

    @admin.display(description='Pré-visualização da foto')
    def preview_foto(self, obj: Pessoa):
        if not obj.pk or not obj.foto:
            return 'Sem foto cadastrada'
        url = reverse('portaria:foto_pessoa', args=[obj.pk])
        return format_html(
            '<img src="{}" style="max-height:140px;border-radius:8px;border:1px solid #d1d5db;" />',
            url,
        )

    @admin.display(description='Resumo do encoding facial')
    def encoding_resumo(self, obj: Pessoa):
        if not obj.encoding_facial:
            return 'Não gerado'
        return f'Vetor biométrico ativo ({len(obj.encoding_facial)} dimensões)'

    @admin.display(description='Código de barras')
    def barcode_preview(self, obj: Pessoa):
        if not obj.pk or not obj.codigo_barras:
            return 'Código ainda não gerado'
        url = reverse('portaria:barcode_pessoa', args=[obj.pk])
        return format_html(
            '<div>'
            '<img src="{}" alt="Código de barras" '
            'style="max-width:320px;width:100%;background:#fff;padding:6px;border:1px solid #d1d5db;border-radius:8px;" />'
            '<div style="margin-top:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;">'
            '<a href="{}" target="_blank" rel="noopener" class="button">Abrir imagem</a>'
            '<button type="button" class="button" '
            'onclick="const w=window.open(\'{}\', \'_blank\', \'noopener,width=700,height=400\');'
            'if(w){{w.addEventListener(\'load\',()=>{{w.focus();w.print();}});}}">'
            'Imprimir</button>'
            '<span style="color:#6b7280;font-size:12px;">{}</span>'
            '</div></div>',
            url,
            url,
            url,
            obj.codigo_barras,
        )

    def changelist_view(self, request, extra_context=None):
        registrar_log_biometrico(
            request.user,
            pessoa=None,
            acao='ADMIN_LISTA_PESSOAS',
            detalhes='Consulta à lista de pessoas no painel administrativo.',
            request=request,
        )
        return super().changelist_view(request, extra_context)

    def change_view(self, request, object_id, form_url='', extra_context=None):
        pessoa = self.get_object(request, object_id)
        if pessoa:
            registrar_log_biometrico(
                request.user,
                pessoa=pessoa,
                acao='ADMIN_CONSULTA_PESSOA',
                detalhes='Acesso ao cadastro biométrico no painel administrativo.',
                request=request,
            )
        return super().change_view(request, object_id, form_url, extra_context)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        registrar_log_biometrico(
            request.user,
            pessoa=obj,
            acao='ADMIN_SALVAR_PESSOA',
            detalhes='Cadastro/atualização de pessoa no Admin.',
            request=request,
        )

    @admin.action(description='Gerar/atualizar encoding facial selecionado')
    def acao_gerar_encodings(self, request, queryset):
        sucesso = 0
        falhas = []
        for pessoa in queryset:
            ok, msg = gerar_e_salvar_encoding(pessoa)
            if ok:
                sucesso += 1
                registrar_log_biometrico(
                    request.user,
                    pessoa=pessoa,
                    acao='GERAR_ENCODING',
                    detalhes=msg,
                    request=request,
                )
            else:
                falhas.append(f'{pessoa.nome}: {msg}')

        if sucesso:
            self.message_user(
                request,
                f'{sucesso} encoding(s) facial(is) gerado(s) com sucesso.',
                level=messages.SUCCESS,
            )
        if falhas:
            self.message_user(
                request,
                'Não foi possível gerar em: ' + ' | '.join(falhas),
                level=messages.WARNING,
            )


@admin.register(Responsavel)
class ResponsavelAdmin(ModelAdmin):
    list_display = ('nome', 'aluno', 'telefone', 'vinculo', 'principal', 'consentimento_lgpd')
    list_filter = ('consentimento_lgpd', 'principal')
    search_fields = ('nome', 'telefone', 'aluno__nome', 'aluno__matricula')


@admin.register(RegraAcesso)
class RegraAcessoAdmin(ModelAdmin):
    list_display = (
        'nome',
        'tipo_pessoa',
        'modalidade',
        'turno',
        'horario_entrada_inicio',
        'horario_entrada_limite',
        'horario_saida_inicio',
        'horario_saida_fim',
        'tolerancia_minutos',
        'ativo',
    )
    list_filter = ('tipo_pessoa', 'modalidade', 'turno', 'ativo')
    search_fields = ('nome',)


@admin.register(Veiculo)
class VeiculoAdmin(ModelAdmin):
    list_display = ('placa', 'modelo', 'cor', 'dono', 'ativo')
    list_filter = ('ativo',)
    search_fields = ('placa', 'modelo', 'dono__nome')


@admin.register(RegistroAcesso)
class RegistroAcessoAdmin(ModelAdmin):
    list_display = (
        'data_hora',
        'pessoa',
        'sentido',
        'metodo',
        'decisao',
        'atraso',
        'fora_do_horario',
        'veiculo',
        'porteiro',
    )
    list_filter = ('sentido', 'metodo', 'decisao', 'atraso', 'fora_do_horario', 'pessoa__tipo')
    search_fields = ('pessoa__nome', 'pessoa__matricula', 'veiculo__placa', 'destino')
    date_hierarchy = 'data_hora'

    def changelist_view(self, request, extra_context=None):
        registrar_log_biometrico(
            request.user,
            pessoa=None,
            acao='ADMIN_CONSULTA_HISTORICO',
            detalhes='Consulta à lista completa de registros de acesso no Admin.',
            request=request,
        )
        return super().changelist_view(request, extra_context)


@admin.register(SolicitacaoSaida)
class SolicitacaoSaidaAdmin(ModelAdmin):
    list_display = (
        'id',
        'aluno',
        'responsavel',
        'status',
        'data_hora_solicitacao',
        'data_hora_expiracao',
        'data_hora_resposta',
        'envio_whatsapp_sucesso',
    )
    list_filter = ('status', 'envio_whatsapp_sucesso')
    search_fields = ('aluno__nome', 'responsavel__nome', 'motivo')


@admin.register(LogConsultaBiometrica)
class LogConsultaBiometricaAdmin(ModelAdmin):
    list_display = ('data_hora', 'usuario', 'acao', 'pessoa', 'ip_origem', 'detalhes')
    list_filter = ('acao',)
    search_fields = ('usuario__username', 'usuario__email', 'pessoa__nome', 'detalhes')
    readonly_fields = ('usuario', 'pessoa', 'acao', 'detalhes', 'ip_origem', 'data_hora')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

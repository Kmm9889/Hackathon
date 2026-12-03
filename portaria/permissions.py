from functools import wraps

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from portaria.models import (
    LogConsultaBiometrica,
    Pessoa,
    RegistroAcesso,
    RegraAcesso,
    Responsavel,
    SolicitacaoSaida,
    Veiculo,
)

GRUPO_ADMINISTRADOR = 'Administrador'
GRUPO_PORTEIRO = 'Porteiro'
GRUPO_FUNCIONARIO = 'Funcionario'
GRUPO_ALUNO = 'Aluno'


def usuario_eh_administrador(user) -> bool:
    if not user or not user.is_authenticated or not user.is_active:
        return False
    return user.is_superuser or user.groups.filter(name=GRUPO_ADMINISTRADOR).exists()


def usuario_eh_porteiro(user) -> bool:
    if not user or not user.is_authenticated or not user.is_active:
        return False
    return usuario_eh_administrador(user) or user.groups.filter(name=GRUPO_PORTEIRO).exists()


def usuario_eh_funcionario(user) -> bool:
    if not user or not user.is_authenticated or not user.is_active:
        return False
    return user.groups.filter(name=GRUPO_FUNCIONARIO).exists()


def usuario_eh_aluno(user) -> bool:
    if not user or not user.is_authenticated or not user.is_active:
        return False
    return user.groups.filter(name=GRUPO_ALUNO).exists()


def obter_perfil_principal(user) -> tuple[str, str]:
    """Retorna (chave_perfil, rotulo_exibicao) para o usuário autenticado."""
    if not user or not user.is_authenticated:
        return ('anonimo', 'Visitante')
    if usuario_eh_administrador(user):
        return ('admin', 'Administração')
    if usuario_eh_porteiro(user):
        return ('porteiro', 'Porteiro')
    if usuario_eh_funcionario(user):
        return ('funcionario', 'Funcionário / Professor')
    if usuario_eh_aluno(user):
        return ('aluno', 'Aluno')
    grupos = list(user.groups.values_list('name', flat=True))
    if grupos:
        return ('custom', ', '.join(grupos))
    return ('aluno', 'Aluno')


def obter_url_destino_usuario(user) -> str:
    """Define a tela inicial padrão conforme o perfil do usuário após o login."""
    if usuario_eh_administrador(user):
        return 'portaria:painel_administrativo'
    if usuario_eh_porteiro(user):
        return 'portaria:tela_portaria'
    return 'portaria:meus_dados'


def contar_administradores_ativos() -> int:
    User = get_user_model()
    return (
        User.objects.filter(is_active=True)
        .filter(Q(is_superuser=True) | Q(groups__name=GRUPO_ADMINISTRADOR))
        .distinct()
        .count()
    )


def usuario_pode_exportar_csv(user) -> bool:
    """Exportação completa do histórico é exclusiva da Administração."""
    return usuario_eh_administrador(user)


def requer_perfil_portaria(view_func):
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not usuario_eh_porteiro(request.user):
            raise PermissionDenied('Acesso restrito a porteiros e administradores.')
        return view_func(request, *args, **kwargs)

    return _wrapped


def requer_perfil_administrador(view_func):
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not usuario_eh_administrador(request.user):
            raise PermissionDenied('Acesso restrito à administração.')
        return view_func(request, *args, **kwargs)

    return _wrapped


def configurar_grupos_padrao():
    """Cria ou atualiza os grupos padrão (Administrador, Porteiro, Funcionario, Aluno)."""
    admin_group, _ = Group.objects.get_or_create(name=GRUPO_ADMINISTRADOR)
    porteiro_group, _ = Group.objects.get_or_create(name=GRUPO_PORTEIRO)
    funcionario_group, _ = Group.objects.get_or_create(name=GRUPO_FUNCIONARIO)
    aluno_group, _ = Group.objects.get_or_create(name=GRUPO_ALUNO)

    User = get_user_model()
    modelos_admin = [Pessoa, Responsavel, RegraAcesso, Veiculo, RegistroAcesso, SolicitacaoSaida, User, Group]
    perms_admin = []
    for model in modelos_admin:
        ct = ContentType.objects.get_for_model(model)
        perms_admin.extend(Permission.objects.filter(content_type=ct))
    ct_log = ContentType.objects.get_for_model(LogConsultaBiometrica)
    perms_admin.extend(Permission.objects.filter(content_type=ct_log, codename='view_logconsultabiometrica'))
    ct_perm = ContentType.objects.get_for_model(Permission)
    perms_admin.extend(Permission.objects.filter(content_type=ct_perm, codename='view_permission'))
    admin_group.permissions.set(perms_admin)

    codenames_porteiro = [
        'view_pessoa',
        'add_pessoa',
        'view_responsavel',
        'view_regraacesso',
        'view_veiculo',
        'add_veiculo',
        'view_registroacesso',
        'add_registroacesso',
        'view_solicitacaosaida',
        'add_solicitacaosaida',
        'change_solicitacaosaida',
    ]
    cts_portaria = ContentType.objects.get_for_models(
        Pessoa, Responsavel, RegraAcesso, Veiculo, RegistroAcesso, SolicitacaoSaida
    ).values()
    perms_porteiro = Permission.objects.filter(content_type__in=cts_portaria, codename__in=codenames_porteiro)
    porteiro_group.permissions.set(perms_porteiro)

    ct_reg = ContentType.objects.get_for_model(RegistroAcesso)
    perms_proprios = Permission.objects.filter(content_type=ct_reg, codename='view_registroacesso')
    funcionario_group.permissions.set(perms_proprios)
    aluno_group.permissions.set(perms_proprios)

    return admin_group, porteiro_group, funcionario_group, aluno_group

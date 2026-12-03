from portaria.permissions import (
    obter_perfil_principal,
    usuario_eh_administrador,
    usuario_eh_porteiro,
)


def perfil_usuario(request):
    user = getattr(request, 'user', None)
    chave, rotulo = obter_perfil_principal(user)
    return {
        'perfil_chave': chave,
        'perfil_rotulo': rotulo,
        'eh_admin': usuario_eh_administrador(user),
        'eh_porteiro': usuario_eh_porteiro(user),
    }

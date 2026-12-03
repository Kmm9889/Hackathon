from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q


class EmailInstitutionalBackend(ModelBackend):
    """Autentica usuários utilizando o e-mail institucional (com fallback para username)."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        UserModel = get_user_model()
        ident = (kwargs.get('email') or username or '').strip()
        if not ident or password is None:
            return None

        user = (
            UserModel.objects.filter(Q(email__iexact=ident) | Q(username__iexact=ident))
            .order_by('id')
            .first()
        )
        if user and user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from portaria.models import Pessoa, RegraAcesso, TipoPessoa
from portaria.permissions import GRUPO_ALUNO, configurar_grupos_padrao

User = get_user_model()


class RegraAcessoForm(forms.ModelForm):
    class Meta:
        model = RegraAcesso
        fields = [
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
        ]
        widgets = {
            'horario_entrada_inicio': forms.TimeInput(attrs={'type': 'time'}),
            'horario_entrada_limite': forms.TimeInput(attrs={'type': 'time'}),
            'horario_saida_inicio': forms.TimeInput(attrs={'type': 'time'}),
            'horario_saida_fim': forms.TimeInput(attrs={'type': 'time'}),
        }


class EmailAuthenticationForm(AuthenticationForm):
    username = forms.CharField(
        label='E-mail institucional',
        widget=forms.EmailInput(
            attrs={
                'autofocus': True,
                'class': 'input',
                'placeholder': 'nome@ifnmg.edu.br',
                'autocomplete': 'email',
            }
        ),
    )
    password = forms.CharField(
        label='Senha',
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                'class': 'input',
                'placeholder': 'Sua senha',
                'autocomplete': 'current-password',
            }
        ),
    )


class CadastroUsuarioForm(forms.Form):
    nome = forms.CharField(
        label='Nome completo',
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex: Maria Souza Oliveira'}),
    )
    email = forms.EmailField(
        label='E-mail institucional',
        widget=forms.EmailInput(attrs={'class': 'input', 'placeholder': 'nome@aluno.ifnmg.edu.br'}),
    )
    matricula = forms.CharField(
        label='Matrícula ou SIAPE (opcional)',
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'Para vincular ao seu cadastro'}),
    )
    senha = forms.CharField(
        label='Senha',
        widget=forms.PasswordInput(attrs={'class': 'input', 'placeholder': 'Mínimo 8 caracteres'}),
    )
    confirmar_senha = forms.CharField(
        label='Confirmar senha',
        widget=forms.PasswordInput(attrs={'class': 'input', 'placeholder': 'Repita a senha'}),
    )

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if '@' not in email:
            raise ValidationError('Informe um e-mail válido.')

        dominio = email.split('@', 1)[1]
        dominios_permitidos = [d.lstrip('@').lower() for d in getattr(settings, 'ALLOWED_EMAIL_DOMAINS', [])]
        if dominios_permitidos and dominio not in dominios_permitidos:
            permitidos_str = ', '.join(f'@{d}' for d in dominios_permitidos)
            raise ValidationError(
                f'Use um e-mail institucional permitido ({permitidos_str}).'
            )

        if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
            raise ValidationError('Já existe uma conta cadastrada com este e-mail.')
        return email

    def clean_matricula(self):
        return (self.cleaned_data.get('matricula') or '').strip()

    def clean(self):
        cleaned = super().clean()
        senha = cleaned.get('senha')
        confirmar = cleaned.get('confirmar_senha')
        if senha and confirmar and senha != confirmar:
            self.add_error('confirmar_senha', 'As senhas não conferem.')
        if senha:
            try:
                validate_password(senha)
            except ValidationError as exc:
                self.add_error('senha', exc)

        email = cleaned.get('email')
        matricula = cleaned.get('matricula')
        if email:
            pessoa = None
            if matricula:
                pessoa = Pessoa.objects.filter(matricula=matricula).first()
            if pessoa is None:
                pessoa = Pessoa.objects.filter(email__iexact=email).first()
            if pessoa and pessoa.usuario_id is not None:
                raise ValidationError(
                    'A matrícula ou e-mail informado já está vinculado a outro usuário.'
                )
            cleaned['_pessoa_vinculada'] = pessoa
        return cleaned

    @transaction.atomic
    def save(self):
        configurar_grupos_padrao()
        nome = ' '.join(self.cleaned_data['nome'].split())
        partes = nome.split(' ', 1)
        first_name = partes[0][:150]
        last_name = partes[1][:150] if len(partes) > 1 else ''
        email = self.cleaned_data['email']
        matricula = self.cleaned_data.get('matricula') or None

        user = User.objects.create_user(
            username=email,
            email=email,
            password=self.cleaned_data['senha'],
            first_name=first_name,
            last_name=last_name,
            is_staff=False,
            is_superuser=False,
        )
        aluno_group = Group.objects.get(name=GRUPO_ALUNO)
        user.groups.add(aluno_group)

        pessoa = self.cleaned_data.get('_pessoa_vinculada')
        if pessoa:
            pessoa.usuario = user
            if not pessoa.email:
                pessoa.email = email
            pessoa.save(update_fields=['usuario', 'email'])
        else:
            Pessoa.objects.create(
                nome=nome,
                tipo=TipoPessoa.ALUNO,
                matricula=matricula,
                email=email,
                usuario=user,
                ativo=True,
            )
        return user


class PerfilGrupoForm(forms.Form):
    nome = forms.CharField(
        label='Nome do perfil (grupo)',
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex: Coordenação de Curso'}),
    )
    permissoes = forms.ModelMultipleChoiceField(
        label='Permissões do perfil',
        queryset=Permission.objects.filter(content_type__app_label__in=['portaria', 'auth'])
        .select_related('content_type')
        .order_by('content_type__model', 'codename'),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

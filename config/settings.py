"""
Configurações do projeto Django - IFNMG Face Access.
"""

import os
import sys
from pathlib import Path

from django.templatetags.static import static
from django.urls import reverse_lazy

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')


def env_bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ('1', 'true', 'yes', 'on', 'sim')


def env_list(name: str, default: list[str] | None = None) -> list[str]:
    val = os.getenv(name, '')
    items = [item.strip() for item in val.split(',') if item.strip()]
    return items if items else (default or [])


SECRET_KEY = os.getenv(
    'DJANGO_SECRET_KEY',
    'django-insecure-ifnmg-face-access-dev-only-change-in-prod',
)

DEBUG = env_bool('DJANGO_DEBUG', True)

ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', ['localhost', '127.0.0.1', '*'] if DEBUG else ['localhost', '127.0.0.1'])

CSRF_TRUSTED_ORIGINS = env_list('CSRF_TRUSTED_ORIGINS', [])

INSTALLED_APPS = [
    'unfold',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'portaria',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'portaria.middleware.AccessDeniedRedirectMiddleware',
    'portaria.middleware.AdminAccessMiddleware',
    'portaria.middleware.APIErrorMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'portaria.context_processors.perfil_usuario',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# ---------------------------------------------------------------------------
# Logs de segurança e de erro
# O usuário recebe uma mensagem simples; o detalhe fica no arquivo de log.
# ---------------------------------------------------------------------------
LOGS_DIR = BASE_DIR / 'logs'
try:
    LOGS_DIR.mkdir(exist_ok=True)
except OSError:
    # Em ambientes somente leitura o console continua funcionando.
    pass

LOG_LEVEL = os.getenv('DJANGO_LOG_LEVEL', 'INFO').upper()

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'ifnmg': {
            'format': '[{asctime}] {levelname} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'ifnmg',
        },
        'arquivo': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': str(LOGS_DIR / 'ifnmg-face-access.log'),
            'maxBytes': 5 * 1024 * 1024,
            'backupCount': 5,
            'formatter': 'ifnmg',
            'encoding': 'utf-8',
            'delay': True,
        },
    },
    'root': {
        'handlers': ['console', 'arquivo'],
        'level': LOG_LEVEL,
    },
    'loggers': {
        'django': {
            'handlers': ['console', 'arquivo'],
            'level': LOG_LEVEL,
            'propagate': False,
        },
        'django.request': {
            'handlers': ['console', 'arquivo'],
            'level': 'ERROR',
            'propagate': False,
        },
        'portaria': {
            'handlers': ['console', 'arquivo'],
            'level': LOG_LEVEL,
            'propagate': False,
        },
        'portaria.security': {
            'handlers': ['console', 'arquivo'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}

SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'

DATABASE_URL = os.getenv('DATABASE_URL', '').strip()
if DATABASE_URL and ('test' not in sys.argv or env_bool('USE_POSTGRES_FOR_TESTS', False)):
    eh_postgres = DATABASE_URL.startswith(('postgres://', 'postgresql://'))
    DATABASES = {
        'default': dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=600,
            ssl_require=(
                eh_postgres
                and 'sslmode' not in DATABASE_URL
                and 'localhost' not in DATABASE_URL
                and '127.0.0.1' not in DATABASE_URL
            ),
        )
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'pt-br'
TIME_ZONE = 'America/Sao_Paulo'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

AUTHENTICATION_BACKENDS = [
    'portaria.auth_backend.EmailInstitutionalBackend',
    'django.contrib.auth.backends.ModelBackend',
]

ALLOWED_EMAIL_DOMAINS = [
    d.lstrip('@').lower()
    for d in env_list('ALLOWED_EMAIL_DOMAINS', ['ifnmg.edu.br', 'aluno.ifnmg.edu.br'])
]

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'portaria:pos_login'
LOGOUT_REDIRECT_URL = 'login'

# Recuperação de senha (em desenvolvimento o e-mail é impresso no console)
EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'IFNMG Face Access <nao-responder@ifnmg.edu.br>')

DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Reconhecimento Facial
FACE_MODEL_NAME = os.getenv('FACE_MODEL_NAME', 'SFace')
FACE_DETECTOR_BACKEND = os.getenv('FACE_DETECTOR_BACKEND', 'opencv')
FACE_DISTANCE_THRESHOLD = float(os.getenv('FACE_DISTANCE_THRESHOLD', '0.55'))

# WhatsApp Cloud API (Meta)
WHATSAPP_ENABLED = env_bool('WHATSAPP_ENABLED', False)
WHATSAPP_API_VERSION = os.getenv('WHATSAPP_API_VERSION', 'v21.0')
WHATSAPP_PHONE_NUMBER_ID = os.getenv('WHATSAPP_PHONE_NUMBER_ID', '').strip()
WHATSAPP_ACCESS_TOKEN = os.getenv('WHATSAPP_ACCESS_TOKEN', '').strip()
WHATSAPP_VERIFY_TOKEN = os.getenv('WHATSAPP_VERIFY_TOKEN', 'ifnmg-face-access-verify').strip()
WHATSAPP_APP_SECRET = os.getenv('WHATSAPP_APP_SECRET', '').strip()
WHATSAPP_TEMPLATE_SAIDA = os.getenv('WHATSAPP_TEMPLATE_SAIDA', 'autorizacao_saida_menor').strip()
WHATSAPP_TEMPLATE_AVISO = os.getenv('WHATSAPP_TEMPLATE_AVISO', 'aviso_movimentacao_aluno').strip()
WHATSAPP_TEMPLATE_LANG = os.getenv('WHATSAPP_TEMPLATE_LANG', 'pt_BR').strip()

# Portaria
SOLICITACAO_EXPIRACAO_MINUTOS = int(os.getenv('SOLICITACAO_EXPIRACAO_MINUTOS', '10'))

# Django Unfold (Admin unificado com identidade IFNMG)
UNFOLD = {
    'SITE_TITLE': 'IFNMG Face Access – Administração',
    'SITE_HEADER': 'IFNMG Face Access – Administração',
    'SITE_SUBHEADER': 'Campus Pirapora',
    'SITE_URL': reverse_lazy('portaria:tela_portaria'),
    'SITE_LOGO': lambda request: static('portaria/ifnmg-logo.svg'),
    'SITE_ICON': lambda request: static('portaria/ifnmg-logo.svg'),
    'SHOW_VIEW_ON_SITE': True,
    'SHOW_HISTORY': True,
    'THEME': 'light',
    'COLORS': {
        'primary': {
            '50': '#f0fdf4',
            '100': '#dcfce7',
            '200': '#bbf7d0',
            '300': '#86efac',
            '400': '#4ade80',
            '500': '#16a34a',
            '600': '#007a33',
            '700': '#006128',
            '800': '#004d1f',
            '900': '#14532d',
            '950': '#052e16',
        },
    },
    'STYLES': [
        lambda request: static('portaria/unfold-ifnmg.css'),
    ],
    'DASHBOARD_CALLBACK': 'portaria.admin_dashboard.dashboard_callback',
    'SIDEBAR': {
        'show_search': True,
        'show_all_applications': True,
        'navigation': [
            {
                'title': 'Navegação Unificada',
                'separator': True,
                'items': [
                    {
                        'title': 'Painel Inicial',
                        'icon': 'dashboard',
                        'link': reverse_lazy('admin:index'),
                    },
                    {
                        'title': 'Portaria',
                        'icon': 'meeting_room',
                        'link': reverse_lazy('portaria:tela_portaria'),
                    },
                    {
                        'title': 'Painel & Perfis',
                        'icon': 'admin_panel_settings',
                        'link': reverse_lazy('portaria:painel_administrativo'),
                    },
                    {
                        'title': 'Histórico & CSV',
                        'icon': 'history',
                        'link': reverse_lazy('portaria:historico'),
                    },
                    {
                        'title': 'Meus Dados',
                        'icon': 'person',
                        'link': reverse_lazy('portaria:meus_dados'),
                    },
                ],
            },
            {
                'title': 'Gestão do Campus',
                'separator': True,
                'items': [
                    {
                        'title': 'Pessoas e Biometria',
                        'icon': 'badge',
                        'link': reverse_lazy('admin:portaria_pessoa_changelist'),
                    },
                    {
                        'title': 'Regras de Horário',
                        'icon': 'schedule',
                        'link': reverse_lazy('admin:portaria_regraacesso_changelist'),
                    },
                    {
                        'title': 'Registros de Acesso',
                        'icon': 'fact_check',
                        'link': reverse_lazy('admin:portaria_registroacesso_changelist'),
                    },
                    {
                        'title': 'Solicitações de Saída',
                        'icon': 'exit_to_app',
                        'link': reverse_lazy('admin:portaria_solicitacaosaida_changelist'),
                    },
                    {
                        'title': 'Responsáveis',
                        'icon': 'family_restroom',
                        'link': reverse_lazy('admin:portaria_responsavel_changelist'),
                    },
                    {
                        'title': 'Veículos',
                        'icon': 'directions_car',
                        'link': reverse_lazy('admin:portaria_veiculo_changelist'),
                    },
                    {
                        'title': 'Auditoria LGPD',
                        'icon': 'security',
                        'link': reverse_lazy('admin:portaria_logconsultabiometrica_changelist'),
                    },
                    {
                        'title': 'Usuários',
                        'icon': 'manage_accounts',
                        'link': reverse_lazy('admin:auth_user_changelist'),
                    },
                    {
                        'title': 'Perfis (Grupos)',
                        'icon': 'groups',
                        'link': reverse_lazy('admin:auth_group_changelist'),
                    },
                ],
            },
        ],
    },
}

from django.apps import AppConfig


class PortariaConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'portaria'
    verbose_name = 'Controle de Acesso e Portaria'

    def ready(self):
        import portaria.signals  # noqa: F401

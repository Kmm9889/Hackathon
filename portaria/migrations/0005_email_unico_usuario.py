from django.db import migrations


def normalizar_emails_usuarios(apps, schema_editor):
    User = apps.get_model('auth', 'User')
    Pessoa = apps.get_model('portaria', 'Pessoa')

    # Normaliza e-mails para minúsculas e remove duplicatas legadas com segurança.
    vistos = {}
    for user in User.objects.all().order_by('id'):
        email = (user.email or '').strip().lower()
        username = (user.username or '').strip()
        if not email:
            if user.email != email:
                user.email = email
                user.save(update_fields=['email'])
            continue

        if email in vistos:
            # Mantém a conta mais antiga; desativa duplicata legada para não bloquear o índice único.
            user.email = ''
            user.is_active = False
            # Evita conflito futuro se username era o e-mail.
            if user.username.lower() == email:
                user.username = f'desativado-{user.pk}'
            user.save(update_fields=['email', 'is_active', 'username'])
            continue

        vistos[email] = user.pk
        updates = []
        if user.email != email:
            user.email = email
            updates.append('email')
        # Se username já era o e-mail, mantém normalizado também.
        if username and '@' in username and username.lower() == email and user.username != email:
            user.username = email
            updates.append('username')
        if updates:
            user.save(update_fields=updates)

    # Normaliza e-mails de Pessoa (campo já é unique=True no modelo).
    vistos_pessoa = {}
    for pessoa in Pessoa.objects.all().order_by('id'):
        email = (pessoa.email or '').strip().lower()
        if not email:
            if pessoa.email != email:
                pessoa.email = None
                pessoa.save(update_fields=['email'])
            continue
        if email in vistos_pessoa:
            pessoa.email = None
            pessoa.save(update_fields=['email'])
            continue
        vistos_pessoa[email] = pessoa.pk
        if pessoa.email != email:
            pessoa.email = email
            pessoa.save(update_fields=['email'])


class Migration(migrations.Migration):

    dependencies = [
        ('portaria', '0004_pessoa_codigo_barras'),
    ]

    operations = [
        migrations.RunPython(normalizar_emails_usuarios, migrations.RunPython.noop),
        migrations.RunSQL(
            sql=(
                "CREATE UNIQUE INDEX IF NOT EXISTS auth_user_email_ci_unique "
                "ON auth_user(LOWER(email)) WHERE email <> '';"
            ),
            reverse_sql="DROP INDEX IF EXISTS auth_user_email_ci_unique;",
        ),
        migrations.RunSQL(
            sql=(
                "CREATE UNIQUE INDEX IF NOT EXISTS portaria_pessoa_email_ci_unique "
                "ON portaria_pessoa(LOWER(email)) WHERE email IS NOT NULL AND email <> '';"
            ),
            reverse_sql="DROP INDEX IF EXISTS portaria_pessoa_email_ci_unique;",
        ),
    ]

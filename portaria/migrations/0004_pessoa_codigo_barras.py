from django.db import migrations, models


def preencher_codigos_barras(apps, schema_editor):
    Pessoa = apps.get_model('portaria', 'Pessoa')
    for pessoa in Pessoa.objects.all().order_by('pk'):
        if pessoa.codigo_barras:
            continue
        codigo = (pessoa.matricula or '').strip() or f'IFNMG-{pessoa.pk:06d}'
        # Garante unicidade mesmo em dados legados inesperados.
        base = codigo[:64]
        candidato = base
        sufixo = 1
        while Pessoa.objects.filter(codigo_barras=candidato).exclude(pk=pessoa.pk).exists():
            sufixo += 1
            candidato = f'{base[:58]}-{sufixo}'
        pessoa.codigo_barras = candidato
        pessoa.save(update_fields=['codigo_barras'])


class Migration(migrations.Migration):

    dependencies = [
        ('portaria', '0003_alter_pessoa_foto'),
    ]

    operations = [
        migrations.AddField(
            model_name='pessoa',
            name='codigo_barras',
            field=models.CharField(
                blank=True,
                editable=False,
                help_text='Gerado automaticamente. Matrícula, quando existir, ou código único do sistema.',
                max_length=64,
                null=True,
                unique=True,
                verbose_name='Código de barras',
            ),
        ),
        migrations.RunPython(preencher_codigos_barras, migrations.RunPython.noop),
    ]

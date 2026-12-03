from django.core.management.base import BaseCommand

from portaria.models import Pessoa


class Command(BaseCommand):
    help = (
        'Gera codigo_barras para pessoas que ainda não possuem. '
        'Não altera códigos já existentes.'
    )

    def handle(self, *args, **options):
        atualizados = 0
        ignorados = 0
        for pessoa in Pessoa.objects.all().order_by('pk'):
            if pessoa.codigo_barras:
                ignorados += 1
                continue
            # save() aplica a regra: matrícula ou código único gerado.
            pessoa.save(update_fields=['codigo_barras'])
            atualizados += 1
            self.stdout.write(f'  {pessoa.nome}: {pessoa.codigo_barras}')

        self.stdout.write(
            self.style.SUCCESS(
                f'Códigos de barras: {atualizados} gerado(s), {ignorados} já existente(s).'
            )
        )

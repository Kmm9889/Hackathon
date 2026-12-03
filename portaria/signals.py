import logging

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from portaria.models import Pessoa, Responsavel
from portaria.services.facial import gerar_e_salvar_encoding

logger = logging.getLogger(__name__)


@receiver(pre_save, sender=Pessoa)
def limpar_encoding_se_foto_ou_consentimento_mudar(sender, instance: Pessoa, **kwargs):
    """Garante conformidade LGPD e reprocessamento quando foto ou consentimento muda."""
    if not instance.consentimento_biometrico:
        instance.encoding_facial = None
        instance.encoding_modelo = ''
        return

    if instance.pk:
        anterior = Pessoa.objects.filter(pk=instance.pk).only('foto').first()
        if anterior and (anterior.foto.name != (instance.foto.name if instance.foto else '')):
            instance.encoding_facial = None
            instance.encoding_modelo = ''


@receiver(post_save, sender=Pessoa)
def atualizar_encoding_ao_salvar_pessoa(sender, instance: Pessoa, **kwargs):
    """
    Gera o encoding facial automaticamente ao cadastrar/atualizar uma pessoa
    quando houver foto, consentimento LGPD válido e nenhum encoding salvo.
    """
    if not instance.foto or not instance.tem_consentimento_valido():
        return
    if instance.encoding_facial:
        return
    ok, msg = gerar_e_salvar_encoding(instance)
    if not ok:
        logger.info('Encoding não gerado automaticamente para %s: %s', instance.nome, msg)


@receiver(post_save, sender=Responsavel)
def atualizar_encoding_ao_salvar_responsavel(sender, instance: Responsavel, **kwargs):
    """Se o responsável der consentimento LGPD após o cadastro do aluno menor, gera o encoding."""
    aluno = instance.aluno
    if not instance.consentimento_lgpd or not aluno.foto or aluno.encoding_facial:
        return
    if aluno.tem_consentimento_valido():
        ok, msg = gerar_e_salvar_encoding(aluno)
        if not ok:
            logger.info('Encoding não gerado após consentimento do responsável de %s: %s', aluno.nome, msg)

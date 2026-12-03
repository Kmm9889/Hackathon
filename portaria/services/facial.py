import base64
import logging
import os

import cv2
import numpy as np
from django.conf import settings

from portaria.models import Pessoa

logger = logging.getLogger(__name__)

_DEEPFACE_READY = False


def _get_deepface():
    """Importa DeepFace sob demanda para manter a inicialização do Django rápida."""
    global _DEEPFACE_READY
    os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
    from deepface import DeepFace

    if not _DEEPFACE_READY:
        try:
            DeepFace.build_model(settings.FACE_MODEL_NAME)
        except Exception as exc:
            logger.warning('Falha ao pré-carregar modelo %s: %s', settings.FACE_MODEL_NAME, exc)
        _DEEPFACE_READY = True
    return DeepFace


def decodificar_imagem_base64(data_url: str) -> np.ndarray | None:
    """Converte data URL base64 enviada pela webcam (getUserMedia) em array BGR do OpenCV."""
    if not data_url:
        return None
    if ',' in data_url:
        _, data_url = data_url.split(',', 1)
    raw = base64.b64decode(data_url)
    arr = np.frombuffer(raw, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    return img


def carregar_imagem_bytes(raw_bytes: bytes) -> np.ndarray | None:
    if not raw_bytes:
        return None
    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def extrair_encoding_imagem(img_input) -> tuple[list[float] | None, str | None]:
    """
    Extrai o vetor facial (embedding) usando DeepFace.
    img_input pode ser caminho de arquivo (str) ou numpy array BGR.
    """
    try:
        DeepFace = _get_deepface()
        reps = DeepFace.represent(
            img_path=img_input,
            model_name=settings.FACE_MODEL_NAME,
            detector_backend=settings.FACE_DETECTOR_BACKEND,
            enforce_detection=True,
            align=True,
        )
        if not reps:
            return None, 'Nenhum rosto detectado na imagem.'
        embedding = reps[0].get('embedding')
        if not embedding:
            return None, 'Não foi possível extrair o vetor facial.'
        return [float(x) for x in embedding], None
    except ValueError:
        return None, 'Nenhum rosto nítido foi detectado na imagem.'
    except Exception:
        logger.exception('Erro ao extrair encoding facial')
        return None, 'Não foi possível processar a imagem. Verifique a foto e tente novamente.'


def validar_rosto_unico(img_input) -> tuple[bool, str]:
    """
    Valida a foto de cadastro: precisa ser uma imagem legível e conter exatamente um rosto.

    Aceita caminho de arquivo, numpy array BGR ou arquivo enviado por formulário.
    Retorna (True, '') quando a foto é válida ou (False, mensagem) caso contrário.
    """
    imagem = img_input
    if hasattr(imagem, 'read'):
        try:
            imagem.seek(0)
        except (AttributeError, OSError):
            pass
        try:
            conteudo = imagem.read()
        finally:
            try:
                imagem.seek(0)
            except (AttributeError, OSError):
                pass
        imagem = carregar_imagem_bytes(conteudo)
        if imagem is None:
            return False, 'O arquivo enviado não é uma imagem válida.'

    try:
        DeepFace = _get_deepface()
        rostos = DeepFace.represent(
            img_path=imagem,
            model_name=settings.FACE_MODEL_NAME,
            detector_backend=settings.FACE_DETECTOR_BACKEND,
            enforce_detection=True,
            align=True,
        )
    except ValueError:
        return False, (
            'Nenhum rosto foi detectado. Envie uma foto nítida, de frente, '
            'com apenas o rosto da pessoa.'
        )
    except Exception:
        logger.exception('Erro ao validar rosto da foto de cadastro')
        return False, 'Não foi possível validar a foto. Envie uma imagem nítida do rosto.'

    if not rostos:
        return False, (
            'Nenhum rosto foi detectado. Envie uma foto nítida, de frente, '
            'com apenas o rosto da pessoa.'
        )
    if len(rostos) > 1:
        return False, (
            'A foto contém mais de um rosto. Envie uma imagem com apenas uma pessoa.'
        )
    return True, ''


def calcular_distancia_cosseno(emb1: list[float], emb2: list[float]) -> float:
    a = np.asarray(emb1, dtype=np.float32)
    b = np.asarray(emb2, dtype=np.float32)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0.0 or norm_b == 0.0:
        return 1.0
    sim = float(np.dot(a, b) / (norm_a * norm_b))
    return 1.0 - sim


def gerar_e_salvar_encoding(pessoa: Pessoa) -> tuple[bool, str]:
    """Gera e persiste o encoding facial respeitando o consentimento LGPD."""
    if not pessoa.foto:
        return False, 'Pessoa não possui foto cadastrada.'
    if not pessoa.tem_consentimento_valido():
        if pessoa.menor_de_idade:
            return False, 'Consentimento LGPD do responsável e da pessoa são obrigatórios para menores.'
        return False, 'Consentimento biométrico (LGPD) não marcado.'

    valido, erro = validar_rosto_unico(pessoa.foto.path)
    if not valido:
        return False, erro

    encoding, erro = extrair_encoding_imagem(pessoa.foto.path)
    if erro or not encoding:
        return False, erro or 'Falha ao gerar encoding.'

    Pessoa.objects.filter(pk=pessoa.pk).update(
        encoding_facial=encoding,
        encoding_modelo=settings.FACE_MODEL_NAME,
    )
    pessoa.encoding_facial = encoding
    pessoa.encoding_modelo = settings.FACE_MODEL_NAME
    return True, f'Encoding gerado com sucesso ({settings.FACE_MODEL_NAME}).'


def identificar_rosto(img_array: np.ndarray) -> dict:
    """Compara o rosto capturado com os encodings ativos e com consentimento LGPD válido."""
    if img_array is None:
        return {'status': 'erro', 'mensagem': 'Imagem da câmera inválida ou vazia.'}

    embedding, erro = extrair_encoding_imagem(img_array)
    if erro or not embedding:
        return {'status': 'sem_rosto', 'mensagem': erro or 'Nenhum rosto detectado.'}

    candidatos = Pessoa.objects.filter(
        ativo=True,
        consentimento_biometrico=True,
        encoding_facial__isnull=False,
    ).prefetch_related('responsaveis')

    melhor_pessoa = None
    menor_distancia = 999.0
    modelo_atual = settings.FACE_MODEL_NAME

    for pessoa in candidatos:
        if not pessoa.tem_consentimento_valido():
            continue
        if pessoa.encoding_modelo and pessoa.encoding_modelo != modelo_atual:
            continue
        enc = pessoa.encoding_facial
        if not isinstance(enc, list) or len(enc) != len(embedding):
            continue
        dist = calcular_distancia_cosseno(embedding, enc)
        if dist < menor_distancia:
            menor_distancia = dist
            melhor_pessoa = pessoa

    threshold = settings.FACE_DISTANCE_THRESHOLD
    if melhor_pessoa is not None and menor_distancia <= threshold:
        confianca = max(0.0, min(100.0, (1.0 - menor_distancia) * 100.0))
        return {
            'status': 'reconhecido',
            'pessoa': melhor_pessoa,
            'distancia': round(menor_distancia, 4),
            'confianca': round(confianca, 1),
        }

    return {
        'status': 'nao_reconhecido',
        'mensagem': 'Rosto não reconhecido na base biométrica.',
        'distancia': round(menor_distancia, 4) if melhor_pessoa else None,
    }

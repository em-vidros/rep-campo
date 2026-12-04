# -*- coding: utf-8 -*-
"""Regras da ficha de visita."""
from .catalogos import CANAIS_REMOTOS, RELATO_MIN, RELATO_MIN_TELEFONE


def classificar_evidencia(tem_foto, tem_geo, tem_passo, canal="presencial", relato=""):
    """Evidencia julgada pelo que aquele canal PODE produzir.

    Por telefone ou video o representante nao esta na loja: exigir GPS e foto
    condenaria todo contato remoto a "leve" para sempre, e o indicador de
    qualidade viraria apenas um medidor de presenca fisica. No remoto o que
    prova o trabalho e o relato substancial mais o proximo passo.
    """
    if canal in CANAIS_REMOTOS:
        if len(relato or "") >= RELATO_MIN and tem_passo:
            return "forte"
        if tem_passo:
            return "media"
        return "leve"
    if tem_foto and tem_geo:
        return "forte"
    if tem_geo and tem_passo:
        return "media"
    return "leve"


def canal_valido(valor):
    from .catalogos import CANAIS_VALIDOS, CANAL_PADRAO
    v = (valor or "").strip().lower()
    return v if v in CANAIS_VALIDOS else CANAL_PADRAO


def local_valido(valor, canal="presencial"):
    """O lugar da interacao, coerente com o canal.

    No remoto o canal MANDA: telefone e ligacao, video e videoconferencia, nao
    importa o que a tela enviou - senao bastaria o aparelho mandar um valor
    velho para aparecer "almoco" numa ficha de telefone.
    Presencial sem lugar devolve None em vez de um palpite: "loja do cliente"
    por omissao encheria o indicador de visitas que ninguem registrou, e o
    resumo mostraria um numero que nao foi medido.
    """
    from .catalogos import LOCAIS_VALIDOS, LOCAL_POR_CANAL_REMOTO
    if canal in LOCAL_POR_CANAL_REMOTO:
        return LOCAL_POR_CANAL_REMOTO[canal]
    v = (valor or "").strip().lower()
    return v if v in LOCAIS_VALIDOS else None


def grupo_da_interacao(local):
    """rua / unidade / remoto - e sem_local para o que veio antes do campo."""
    from .catalogos import GRUPO_POR_LOCAL
    return GRUPO_POR_LOCAL.get((local or "").strip().lower(), "sem_local")


def rotulo_do_local(local):
    from .catalogos import LOCAIS_INTERACAO
    alvo = (local or "").strip().lower()
    for x in LOCAIS_INTERACAO:
        if x["id"] == alvo:
            return x["rot"]
    return ""


def relato_minimo(canal, tipo=None):
    """Telefone e cadastro pedem menos texto; o resto segue a regra cheia."""
    from .catalogos import RELATO_MIN_CADASTRO, RELATO_OBRIGATORIO_MIN
    if tipo == "cadastro":
        return RELATO_MIN_CADASTRO
    if canal == "telefone":
        return RELATO_MIN_TELEFONE
    return RELATO_OBRIGATORIO_MIN


def validar_nota(valor):
    try:
        nota = int(valor) if valor not in (None, "") else None
    except (TypeError, ValueError):
        return None
    if nota is not None and not 0 <= nota <= 10:
        return None
    return nota


def relato_curto(relato):
    return 1 if len(relato or "") < RELATO_MIN else 0

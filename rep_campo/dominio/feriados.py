# -*- coding: utf-8 -*-
"""Dia util por base. Puro: recebe data, devolve se ha expediente.

O resumo diario nao faz sentido em dia sem servico - acusar "0 de 8" num
feriado e cobrar ausencia de quem nao devia estar trabalhando.

A referencia e a cidade principal de cada base: Sao Luis para a Raposa (RAP) e
Imperatriz para a Imperatriz (ITZ). Municipal de uma nao vale para a outra.

Fontes das datas municipais: Lei 3.432/1996 (Sao Luis) e os decretos anuais de
calendario da Prefeitura de Imperatriz (Dec. 109/2026 e 036/2025).
"""
from datetime import date, timedelta

CIDADE_DA_BASE = {"RAP": "Sao Luis", "ITZ": "Imperatriz"}

# Fixos nacionais. 20/11 entrou por lei federal em 2023 (Lei 14.759).
NACIONAIS_FIXOS = {
    (1, 1): "Confraternizacao Universal",
    (4, 21): "Tiradentes",
    (5, 1): "Dia do Trabalho",
    (9, 7): "Independencia",
    (10, 12): "Nossa Senhora Aparecida",
    (11, 2): "Finados",
    (11, 15): "Proclamacao da Republica",
    (11, 20): "Consciencia Negra",
    (12, 25): "Natal",
}

ESTADUAIS_MA = {(7, 28): "Adesao do Maranhao a Independencia"}

MUNICIPAIS = {
    "RAP": {                      # Sao Luis - Lei 3.432/1996
        (6, 29): "Sao Pedro",
        (9, 8): "Natividade de Nossa Senhora / aniversario de Sao Luis",
        (12, 8): "Nossa Senhora da Conceicao",
    },
    "ITZ": {                      # Imperatriz - decretos anuais da prefeitura
        (7, 16): "Aniversario de Imperatriz",
        (10, 15): "Santa Tereza d'Avila, padroeira",
    },
}


def pascoa(ano):
    """Domingo de Pascoa pelo algoritmo de Meeus/Jones/Butcher."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


def moveis(ano):
    """Datas que andam com a Pascoa. Carnaval e Corpus Christi sao ponto
    facultativo no papel, mas nao ha expediente de verdade em nenhum dos dois."""
    p = pascoa(ano)
    return {
        p - timedelta(days=48): "Carnaval (segunda)",
        p - timedelta(days=47): "Carnaval (terca)",
        p - timedelta(days=2): "Sexta-feira Santa",
        p + timedelta(days=60): "Corpus Christi",
    }


def feriado(data, base, extras=None):
    """Nome do feriado nesta data para esta base, ou None.

    `extras` cobre o que muda por decreto a cada ano: dicionario
    {date: nome} ou {(date, base): nome}.
    """
    chave = (data.month, data.day)
    for tabela in (NACIONAIS_FIXOS, ESTADUAIS_MA):
        if chave in tabela:
            return tabela[chave]
    if chave in MUNICIPAIS.get(base, {}):
        return MUNICIPAIS[base][chave]
    movel = moveis(data.year).get(data)
    if movel:
        return movel
    for k, nome in (extras or {}).items():
        if k == data or k == (data, base):
            return nome
    return None


def tem_expediente(data, base, extras=None):
    """Domingo nao tem. Feriado da base nao tem. Sabado tem (meia jornada)."""
    if data.weekday() == 6:
        return False
    return feriado(data, base, extras) is None


def situacao_do_dia(data, bases, extras=None):
    """Resumo para o boletim: o dia vale para quem?

    Devolve (ha_expediente_em_alguma_base, {base: nome_do_feriado_ou_None}).
    """
    if data.weekday() == 6:
        return False, {b: "Domingo" for b in bases}
    por_base = {b: feriado(data, b, extras) for b in bases}
    return any(v is None for v in por_base.values()), por_base


def dias_uteis_na_semana(data, base, extras=None):
    """Quantos dias uteis ja passaram nesta semana para esta base.

    Serve para a meta semanal nao cobrar 8 fichas de um dia que foi feriado.
    Conta de segunda ate hoje (ou ate sexta, se hoje for fim de semana).
    """
    ate = min(data.weekday(), 4)
    segunda = data - timedelta(days=data.weekday())
    return sum(1 for i in range(ate + 1)
               if tem_expediente(segunda + timedelta(days=i), base, extras))

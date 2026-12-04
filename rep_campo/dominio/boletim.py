# -*- coding: utf-8 -*-
"""Texto do resumo diario. Puro: recebe numeros, devolve a mensagem.

O resumo existe para tornar a AUSENCIA visivel. Painel so mostra quem
registrou; um dia sem ficha nenhuma nao aparece em lugar nenhum e some. Por
isso o zero vem primeiro e com nome, e nao ha dia sem mensagem.
"""
from . import catalogos as C
from .feriados import CIDADE_DA_BASE, dias_uteis_na_semana
from .metas import META_DIA_UTIL, situacao
from .visitas import grupo_da_interacao, rotulo_do_local

DIAS = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"]
PAINEL = "https://rep-campo.vercel.app/painel"


def _esc(t):
    return (str(t or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _como_chamam(nome, login):
    """O login, nao o primeiro nome: "Tiago Sipiao" e conhecido como Sipiao."""
    if login:
        return login.capitalize()
    partes = (nome or "").strip().split()
    return partes[0] if partes else "?"


def _corta(texto, n):
    """Corta na palavra, nao no meio dela."""
    if len(texto) <= n:
        return texto
    pedaco = texto[:n].rsplit(" ", 1)[0]
    return (pedaco or texto[:n]) + "..."


def _pct(parte, total):
    return round(100.0 * parte / total) if total else None


RELATO_MAX = 700          # relato inteiro; o teto so evita um texto monstro
TEXTO_MAX = 220           # objetivo, assunto, risco, proximo passo


def _linha_rotulo(rotulo, valor, tamanho=TEXTO_MAX):
    """Linha so existe se tiver conteudo - rotulo vazio e ruido."""
    valor = " ".join(str(valor or "").split())
    if not valor:
        return None
    return "  %s %s" % (rotulo, _esc(_corta(valor, tamanho)))


def detalhe_da_ficha(f):
    """A visita inteira, em linhas. Puro: recebe a ficha, devolve texto.

    Por que detalhado desde 27/11: a gerencia comercial (6 gerentes) passou a
    ler o resumo no Telegram em vez de abrir o painel. Com o relato cortado em
    110 caracteres eles liam "o cliente reclamou do pra..." e precisavam
    entrar no painel de qualquer forma - o resumo nao resumia, so avisava.
    """
    extra = f.get("extra") or {}
    linhas = []

    # 1. cabeca: quando, quem, qual cliente
    hora = f.get("hora")
    quem = _como_chamam(None, f.get("usuario_login"))
    linhas.append("• %s%s · <b>%s</b>" % (
        ("%s · " % _esc(hora)) if hora else "",
        _esc(quem), _esc(f.get("cliente_nome") or "?")))

    # 2. onde e o que foi a ficha
    ident = [x for x in (f.get("municipio"), f.get("cliente_codigo")) if x]
    if f.get("prospect"):
        ident.append("prospect")
    # o lugar e mais especifico que o canal ("Obra / canteiro" x "presencial")
    # e ja diz o canal quando e remoto, entao substitui em vez de somar.
    onde = rotulo_do_local(f.get("local_interacao"))
    classe = [x for x in (f.get("tipo"), onde or f.get("canal")) if x]
    termo = extra.get("termometro")
    if termo:
        classe.append("termometro %s" % termo)
    if ident or classe:
        linhas.append("  %s" % _esc(" · ".join(ident + classe)))

    # 3. o miolo da visita
    for rotulo, valor in (("Assunto:", extra.get("assunto")),
                          ("Objetivo:", f.get("objetivo"))):
        ln = _linha_rotulo(rotulo, valor)
        if ln:
            linhas.append(ln)
    relato = " ".join(str(f.get("relato") or "").split())
    if relato:
        linhas.append("  <i>%s</i>" % _esc(_corta(relato, RELATO_MAX)))

    # 4. risco e oportunidade com o motivo, nao so o emoji
    if f.get("risco"):
        linhas.append(_linha_rotulo("⚠️ Risco:", extra.get("risco_qual"))
                      or "  ⚠️ Risco apontado, sem detalhe")
    if f.get("oportunidade"):
        alvo = extra.get("produto") or extra.get("potencial_mes")
        linhas.append(_linha_rotulo("💰 Oportunidade:", alvo)
                      or "  💰 Oportunidade apontada")
    for rotulo, chave in (("Concorrente:", "concorrente"),
                          ("Compra de:", "compra_de_quem"),
                          ("Condicao:", "condicao_pagamento"),
                          ("Prazo de entrega:", "prazo_entrega")):
        ln = _linha_rotulo(rotulo, extra.get(chave))
        if ln:
            linhas.append(ln)

    # 5. o compromisso que ficou
    passo = " ".join(str(f.get("proximo_passo") or "").split())
    if passo:
        de_quem = [x for x in (f.get("prox_responsavel"), f.get("prox_data")) if x]
        linhas.append("  → %s%s" % (
            _esc(_corta(passo, TEXTO_MAX)),
            " (%s)" % _esc(", ".join(de_quem)) if de_quem else ""))
    ln = _linha_rotulo("Encaminhado a", f.get("encaminhado_para"), 60)
    if ln:
        linhas.append(ln)

    # 6. ocorrencia e experiencia do cliente
    if f.get("ocorrencia_num"):
        detalhe = [x for x in (f.get("problema_tipo"),
                               extra.get("problema_tipo")) if x]
        linhas.append("  🔧 Ocorrencia %s%s" % (
            _esc(f["ocorrencia_num"]),
            " · %s" % _esc(detalhe[0]) if detalhe else ""))
    if f.get("exp_nota") is not None:
        nota = int(f["exp_nota"])
        cara = " 👎" if nota <= 6 else (" 👍" if nota >= 9 else "")
        etapa = f.get("exp_etapa")
        coment = " ".join(str(f.get("exp_comentario") or "").split())
        linhas.append("  Experiencia %s: nota %d%s%s" % (
            _esc(etapa or "do cliente"), nota, cara,
            ' - "%s"' % _esc(_corta(coment, 160)) if coment else ""))

    # 7. provas: GPS e foto valem uma linha curta, nao um paragrafo
    provas = []
    if f.get("lat"):
        provas.append("📍 GPS")
    if f.get("foto_arquivo"):
        provas.append("📷 foto")
    # "leve" e o padrao de quase toda ficha: repetir em 13 linhas e ruido.
    if f.get("nivel_evidencia") and f["nivel_evidencia"] != "leve":
        provas.append("evidencia %s" % f["nivel_evidencia"])
    if provas:
        linhas.append("  %s" % _esc(" · ".join(provas)))
    return linhas


def montar(dia, dados):
    """dia = date; dados = saida de repositorios.numeros_do_boletim."""
    reps = dados.get("reps") or []
    # feriado por base: o municipal de Sao Luis nao vale em Imperatriz
    feriados = dados.get("feriado_por_base") or {}
    extras = dados.get("feriados_extra") or {}
    fim_de_semana = dia.weekday() >= 5
    linhas = ["<b>REP Campo</b> · %s, %s" % (DIAS[dia.weekday()],
                                             dia.strftime("%d/%m"))]

    linhas.append("")
    linhas.append("<b>HOJE</b>" + ("  (sem meta: fim de semana)" if fim_de_semana else ""))
    total_hoje = 0
    for r in reps:
        nome = _como_chamam(r.get("nome"), r.get("login"))
        hoje = int(r.get("hoje") or 0)
        total_hoje += hoje
        folga = feriados.get(r.get("base"))
        if folga:
            cidade = CIDADE_DA_BASE.get(r.get("base"), r.get("base") or "?")
            linhas.append("%s  feriado em %s" % (_esc(nome).ljust(9), _esc(cidade)))
            linhas.append("%s  %s" % (" " * 9, _esc(folga)))
            if hoje:
                linhas.append("%s  ainda registrou %d ficha%s"
                              % (" " * 9, hoje, "s" if hoje > 1 else ""))
            continue
        if fim_de_semana:
            linhas.append("%s  %d" % (_esc(nome).ljust(9), hoje))
        else:
            marca = "" if hoje >= META_DIA_UTIL else ("  ⚠️" if hoje == 0 else "")
            linhas.append("%s  %d de %d%s" % (_esc(nome).ljust(9), hoje,
                                              META_DIA_UTIL, marca))
        if hoje == 0 and r.get("ultima_ficha"):
            dias = (dia - r["ultima_ficha"]).days
            if dias >= 1:
                linhas.append("%s  ultima ficha ha %d dia%s"
                              % (" " * 9, dias, "s" if dias > 1 else ""))
        elif hoje == 0 and not r.get("ultima_ficha"):
            linhas.append("%s  nunca registrou uma ficha" % (" " * 9))

    linhas.append("")
    linhas.append("<b>SEMANA</b>")
    soma_sem = soma_cli = soma_gps = soma_passo = 0
    for r in reps:
        nome = _como_chamam(r.get("nome"), r.get("login"))
        sem = int(r.get("semana") or 0)
        uteis = dias_uteis_na_semana(dia, r.get("base"), extras)
        s = situacao(int(r.get("hoje") or 0), sem, dia, dias_uteis_vividos=uteis)
        soma_sem += sem
        soma_cli += int(r.get("clientes_semana") or 0)
        soma_gps += int(r.get("com_gps") or 0)
        soma_passo += int(r.get("com_passo") or 0)
        linhas.append("%s  %d de %d  (%d%%)%s"
                      % (_esc(nome).ljust(9), sem, s["meta_semana"],
                         s["pct_semana"] or 0, "" if s["em_dia"] else "  ⚠️"))

    if soma_sem:
        linhas.append("")
        linhas.append("<b>QUALIDADE na semana</b>")
        linhas.append("clientes distintos  %d" % soma_cli)
        linhas.append("com GPS             %d%%" % (_pct(soma_gps, soma_sem) or 0))
        linhas.append("com proximo passo   %d%%" % (_pct(soma_passo, soma_sem) or 0))
        medios = [int(r["relato_medio"]) for r in reps if r.get("relato_medio")]
        if medios:
            linhas.append("relato medio        %d caracteres"
                          % (sum(medios) // len(medios)))

    fichas = dados.get("fichas_do_dia") or []
    if fichas:
        # Separado em rua / nossa unidade / remoto por pedido do Ricardo
        # (04/12/2026): visita na rua, cliente que veio ao balcao e contato por
        # telefone sao esforcos diferentes e nao podiam seguir na mesma pilha.
        for grupo, titulo in C.GRUPOS_INTERACAO:
            do_grupo = [f for f in fichas
                        if grupo_da_interacao(f.get("local_interacao")) == grupo]
            if not do_grupo:
                continue
            linhas.append("")
            linhas.append("<b>%s (%d)</b>" % (titulo, len(do_grupo)))
            for f in do_grupo:
                linhas.append("")
                linhas.extend(detalhe_da_ficha(f))
        sobra = int(dados.get("total_do_dia") or 0) - len(fichas)
        if sobra > 0:
            linhas.append("")
            linhas.append("<i>+%d ficha%s no painel</i>"
                          % (sobra, "s" if sobra > 1 else ""))

    pend = []
    if dados.get("cadastro_abertas"):
        pend.append("%d correcao de cadastro em aberto" % dados["cadastro_abertas"]
                    if dados["cadastro_abertas"] == 1
                    else "%d correcoes de cadastro em aberto" % dados["cadastro_abertas"])
    if dados.get("buscas_endereco"):
        pend.append("%d busca de endereco com o representante" % dados["buscas_endereco"]
                    if dados["buscas_endereco"] == 1
                    else "%d buscas de endereco com o representante" % dados["buscas_endereco"])
    if pend:
        linhas.append("")
        linhas.append("<b>PENDENCIAS</b>")
        linhas.extend(pend)

    if total_hoje == 0 and not fim_de_semana:
        linhas.append("")
        linhas.append("<i>Nenhuma ficha hoje.</i>")

    linhas.append("")
    linhas.append('<a href="%s">abrir o painel</a>' % PAINEL)
    return "\n".join(linhas)


LIMITE_TELEGRAM = 4096
RODAPE_MAX = len("\n<i>(99 de 99)</i>")


def partes(texto, limite=LIMITE_TELEGRAM):
    """Divide o resumo em mensagens que o Telegram aceita.

    Acima de 4096 caracteres o Telegram recusa a mensagem INTEIRA. Antes o
    texto era truncado, o que apagava justamente o fim do dia mais movimentado
    - e o fim e onde estao as ultimas visitas. Dividir preserva tudo.

    Corta entre linhas, nunca no meio de uma: HTML partido no meio de uma tag
    faz o Telegram recusar a mensagem.
    """
    cabeca = texto.split("\n", 1)[0]
    continua = "%s <i>(continuacao)</i>\n" % cabeca
    # O teto desconta o que a divisao ACRESCENTA depois: a cabeca de
    # continuacao e o "(2 de 3)". Uma reserva fixa nao servia - a cabeca
    # carrega a data e passava dos 40 caracteres, e a parte 2 saia com 4104.
    # O Telegram recusa a mensagem inteira acima de 4096, nao corta.
    teto = limite - len(continua) - RODAPE_MAX
    # Agrupa por paragrafo: cada ficha e um paragrafo e precisa chegar
    # inteira. Dividir linha a linha partiria uma visita entre duas
    # mensagens, e o leitor veria o relato sem saber de quem era.
    blocos, atual, tam = [], [], 0
    for par in texto.split("\n\n"):
        if len(par) > teto:                      # paragrafo sozinho estoura
            par = par[:teto - 3] + "..."
        if atual and tam + len(par) + 2 > teto:
            blocos.append("\n\n".join(atual))
            atual, tam = [], 0
        atual.append(par)
        tam += len(par) + 2
    if atual:
        blocos.append("\n\n".join(atual))
    if len(blocos) <= 1:
        return blocos or [texto]
    saida = []
    for i, b in enumerate(blocos):
        corpo = b if i == 0 else continua + b
        saida.append("%s\n<i>(%d de %d)</i>" % (corpo, i + 1, len(blocos)))
    return saida

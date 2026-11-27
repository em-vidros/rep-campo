# -*- coding: utf-8 -*-
"""Resumo diario do campo. Monta, manda uma vez por dia e registra."""
from datetime import date, datetime, timedelta, timezone

from rep_campo.dominio import boletim as dom
from rep_campo.dominio import feriados as dom_feriados
from rep_campo.infra import repositorios as repo


def hoje_sp():
    """A data de Sao Paulo (-03). O servidor pensa em UTC; o campo, nao."""
    return (datetime.now(timezone.utc) - timedelta(hours=3)).date()


def feriados_extra():
    """Datas que mudam por decreto a cada ano, fora da tabela fixa.

    Formato na configuracao: "2026-12-24, 2026-10-15:ITZ" - sem base vale
    para todas; com base, so para aquela.
    """
    from rep_campo.infra import email as mod_email
    saida = {}
    for item in (mod_email.conf("FERIADOS_EXTRA") or "").replace(";", ",").split(","):
        item = item.strip()
        if not item:
            continue
        parte, _, base = item.partition(":")
        try:
            d = date.fromisoformat(parte.strip())
        except ValueError:
            continue
        if base.strip():
            saida[(d, base.strip().upper())] = "Feriado local"
        else:
            saida[d] = "Feriado"
    return saida


def montar(db, dia=None):
    """Devolve (dia, texto, dados). `dados` diz se o dia tem expediente."""
    dia = dia or hoje_sp()
    segunda = dia - timedelta(days=dia.weekday())
    dados = repo.numeros_do_boletim(db, dia.isoformat(), segunda.isoformat())
    dados["fichas_do_dia"] = repo.fichas_do_dia(db, dia.isoformat())
    dados["total_do_dia"] = repo.contar_fichas_do_dia(db, dia.isoformat())
    extras = feriados_extra()
    bases = sorted({r.get("base") for r in dados["reps"] if r.get("base")})
    vale, por_base = dom_feriados.situacao_do_dia(dia, bases, extras)
    dados["feriado_por_base"] = por_base
    dados["feriados_extra"] = extras
    dados["dia_util"] = vale
    return dia, dom.montar(dia, dados), dados


def ja_foi_hoje(db, dia):
    db.execute("""CREATE TABLE IF NOT EXISTS boletim_log (
        dia TEXT PRIMARY KEY, enviado_em TEXT, ok INTEGER, erro TEXT)""")
    r = db.execute("SELECT ok FROM boletim_log WHERE dia = %s",
                   (dia.isoformat(),)).fetchone()
    return bool(r and r["ok"])


def _registrar(db, dia, ok, erro):
    db.execute("""INSERT INTO boletim_log (dia, enviado_em, ok, erro)
        VALUES (%s,%s,%s,%s) ON CONFLICT (dia) DO UPDATE SET
        enviado_em = excluded.enviado_em, ok = excluded.ok, erro = excluded.erro""",
        (dia.isoformat(), datetime.now(timezone.utc).isoformat(timespec="seconds"),
         1 if ok else 0, (erro or "")[:400]))
    db.commit()


def enviar(db, dia=None, forcar=False, mandar=None):
    """Uma vez por dia. `forcar` reenvia; `mandar` e injetavel para teste.

    A trava por dia existe porque a rota e publica: sem ela, qualquer um que
    descobrisse o endereco encheria o Telegram do Ricardo.
    """
    if mandar is None:
        from rep_campo.infra.alertas import avisar as mandar
    dia, texto, dados = montar(db, dia)
    # domingo, ou feriado em TODAS as bases: nao ha expediente para cobrar.
    # Acusar "0 de 8" num feriado e cobrar ausencia de quem nao devia trabalhar.
    if not dados.get("dia_util", True):
        motivos = sorted({v for v in (dados.get("feriado_por_base") or {}).values() if v})
        _registrar(db, dia, 1, "")      # trava o dia: o agendador nao insiste
        return {"enviado": False, "motivo": "sem_expediente",
                "detalhe": ", ".join(motivos) or "domingo",
                "dia": dia.isoformat()}
    if not forcar and ja_foi_hoje(db, dia):
        return {"enviado": False, "motivo": "ja_enviado_hoje",
                "dia": dia.isoformat()}
    # Desde 27/11 o resumo traz a ficha inteira e pode passar dos 4096 do
    # Telegram. Vai dividido em vez de truncado; so a PRIMEIRA parte decide
    # o sucesso, senao uma segunda parte que falha marcaria o dia como nao
    # enviado e o agendador repetiria o resumo inteiro no dia seguinte.
    pedacos = dom.partes(texto)
    ok = bool(mandar(pedacos[0]))
    falhas = 0
    if ok:
        for pedaco in pedacos[1:]:
            if not mandar(pedaco):
                falhas += 1
    erro = ""
    if not ok:
        from rep_campo.infra import alertas
        erro = getattr(alertas, "ULTIMO_ERRO_TG", "") or "sem canal configurado"
    elif falhas:
        erro = "%d de %d partes nao sairam" % (falhas, len(pedacos))
    _registrar(db, dia, ok, erro)
    return {"enviado": ok, "dia": dia.isoformat(), "erro": erro,
            "caracteres": len(texto), "partes": len(pedacos)}

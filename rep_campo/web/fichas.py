# -*- coding: utf-8 -*-
"""Fichas: sync offline, leitura e resumo do mês. Borda fina: sem SQL aqui."""
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request, session

from rep_campo.aplicacao import fichas as servico
from rep_campo.aplicacao import recados as app_recados
from rep_campo.dominio import catalogos as C
from rep_campo.dominio.texto import inteiro
from rep_campo.infra import alertas
from rep_campo.infra import db as dbmod
from rep_campo.infra import repositorios as repo
from rep_campo.infra.blob import salvar_foto
from rep_campo.infra.relogio import agora
from rep_campo.web.acesso import base_do_rep, eh_gestor, login_obrigatorio

bp = Blueprint("fichas", __name__)


def _supervisao(db):
    """O bloco que diz ao representante que o dia dele e reportado.

    Fica na tela, sempre - nao e notificacao. Aviso que toca as 19h chega
    quando ele ja nao pode fazer nada; de manha, com o numero de ontem, ele
    ainda consegue recuperar o dia.
    """
    from datetime import timedelta
    from rep_campo.aplicacao.boletim import hoje_sp
    from rep_campo.dominio.metas import meta_do_dia
    ontem = hoje_sp() - timedelta(days=1)
    d = repo.supervisao_do_rep(db, session["login"], ontem.isoformat())
    d["dia"] = ontem.strftime("%d/%m")
    d["meta"] = meta_do_dia(ontem)
    d["hora_envio"] = "19h"
    return d


@bp.route("/api/bootstrap")
@login_obrigatorio
def bootstrap():
    db = dbmod.get_db()
    clientes = repo.clientes_bootstrap(db, base_do_rep())
    municipios = sorted({c["cidade"] for c in clientes if c["cidade"]} |
                        set(C.MUNICIPIOS_MIGRACAO))
    return jsonify({
        "usuario": {"login": session["login"], "nome": session["nome"],
                    "papel": session["papel"]},
        # vai no bootstrap de proposito: o service worker guarda esta resposta,
        # entao o representante le os recados mesmo sem sinal na estrada
        "recados": app_recados.para_o_app(db, session["login"]),
        "supervisao": _supervisao(db) if not eh_gestor() else None,
        "clientes": clientes,
        "municipios": municipios,
        "tipos": C.TIPOS,
        "problemas": C.PROBLEMAS_TECNICOS,
        "mudancas_cadastro": C.MUDANCAS_CADASTRO,
        "mudanca_sumiu": C.MUDANCA_SUMIU,
        "desfechos_sumiu": C.DESFECHOS_SUMIU,
        "campo_por_mudanca": C.CAMPO_POR_MUDANCA,
        "responsaveis": C.RESPONSAVEIS,
        "cesta_preco": C.CESTA_PRECO,
        "concorrentes": C.CONCORRENTES,
        "unidade_preco": C.UNIDADE_PRECO,
        "processos_csat": C.PROCESSOS_CSAT,
        "expedicoes": C.EXPEDICOES,
        "tipos_evidencia": C.TIPOS_EVIDENCIA,
        "max_anexos": C.MAX_ANEXOS,
        "relato_obrigatorio_min": C.RELATO_OBRIGATORIO_MIN,
        "tipos_passo_opcional": list(C.TIPOS_PASSO_OPCIONAL),
        "canais_visita": C.CANAIS_VISITA,
        "canais_remotos": list(C.CANAIS_REMOTOS),
        "locais_interacao": C.LOCAIS_INTERACAO,
        "local_por_canal_remoto": C.LOCAL_POR_CANAL_REMOTO,
        "relato_min_telefone": C.RELATO_MIN_TELEFONE,
        "relato_min_cadastro": C.RELATO_MIN_CADASTRO,
        "etapas_jornada": C.ETAPAS_JORNADA,
        "metrica_por_etapa": C.METRICA_POR_ETAPA,
        "dias_minimos_nps": C.DIAS_MINIMOS_ENTRE_NPS,
        "ultimo_nps": repo.ultimo_nps_por_cliente(db),
        "pergunta_experiencia": C.PERGUNTA_EXPERIENCIA,
        "relato_min": C.RELATO_MIN,
        "gerado_em": agora(),
    })


@bp.route("/api/fichas", methods=["POST"])
@login_obrigatorio
def receber():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("fichas"), list):
        return jsonify({"erro": "payload_invalido"}), 400
    usuario = {"uid": session["uid"], "login": session["login"]}
    aceitas, rejeitadas, ocorrencias = servico.receber_lote(
        dbmod.get_db(), payload["fichas"], usuario,
        salvar_foto=salvar_foto, agora=agora, logger=current_app.logger,
        avisar_cadastro=alertas.alertar_cadastro)
    return jsonify({"aceitas": aceitas, "rejeitadas": rejeitadas,
                    "ocorrencias": ocorrencias, "recebido_em": agora()})


@bp.route("/api/fichas")
@login_obrigatorio
def listar():
    limite = min(inteiro(request.args.get("limite"), 50), 300)
    fichas = repo.listar_fichas(
        dbmod.get_db(), limite,
        usuario_login=None if eh_gestor() else session["login"])
    return jsonify({"fichas": fichas})


@bp.route("/api/resumo")
@login_obrigatorio
def resumo():
    mes = datetime.now(timezone.utc).strftime("%Y-%m")
    r = repo.resumo_mes(
        dbmod.get_db(), mes,
        usuario_login=None if eh_gestor() else session["login"])
    total, validas = r["total"], r["validas"]
    # A meta e do representante, por isso so vai quando o resumo esta filtrado
    # por uma pessoa. Para a gestao o numero somado nao significaria nada.
    meta = None
    if not eh_gestor():
        from datetime import timedelta
        from zoneinfo import ZoneInfo
        from rep_campo.dominio.metas import situacao
        hoje_sp = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        inicio = hoje_sp - timedelta(days=hoje_sp.weekday())
        c = repo.contagem_meta(dbmod.get_db(), session["login"], hoje_sp, inicio)
        meta = situacao(c["hoje"], c["semana"], hoje_sp)
        meta["clientes_semana"] = c["clientes_semana"]

    return jsonify({
        "mes": mes, "total": total, "validas": validas,
        "qualidade": round(100.0 * validas / total, 1) if total else 0.0,
        "por_tipo": r["por_tipo"], "por_nivel": r["por_nivel"],
        "municipios": r["municipios"], "clientes": r["clientes"],
        "meta": meta,
    })

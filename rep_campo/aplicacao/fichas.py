# -*- coding: utf-8 -*-
"""Recebimento do lote offline. Uma ficha por transação, idempotente por uuid.

Hexagonal: não importa `infra` — recebe `salvar_foto` e `agora` por injeção.
O web injeta `blob.salvar_foto` e `relogio.agora`; teste injeta fakes puros.
"""
import json
from datetime import datetime, timezone

from rep_campo.dominio import catalogos as C
from rep_campo.dominio import precos as dom_precos
from rep_campo.dominio.experiencia import metrica_para_etapa
from rep_campo.dominio.ocorrencias import numero_formatado
from rep_campo.dominio.texto import RE_UUID, num_float, texto_limitado


def mudancas_marcadas(extra):
    """Os itens que o representante marcou. Aceita lista ou texto separado."""
    bruto = extra.get("mudancas")
    if isinstance(bruto, list):
        itens = bruto
    else:
        itens = str(bruto or "").split(",")
    return [str(x).strip() for x in itens if str(x).strip()]


def busca_pendente(extra):
    """True quando o cliente sumiu do endereco e a busca ficou com o REP."""
    if C.MUDANCA_SUMIU not in mudancas_marcadas(extra):
        return False
    return str(extra.get("desfecho") or "").strip() == C.DESFECHO_PENDENTE


def _descricao_ocorrencia(tipo, relato, extra):
    """O que quem vai corrigir le na fila.

    Na ficha de cadastro o essencial (o dado novo) esta nos campos do tipo, nao
    no relato. Sem trazer para ca, quem abre a ocorrencia le o relato e ainda
    precisa cacar a ficha para descobrir qual e o endereco certo.
    """
    if tipo != "cadastro":
        return relato
    linhas = []
    marcadas = mudancas_marcadas(extra)

    if C.MUDANCA_SUMIU in marcadas:
        desfecho = str(extra.get("desfecho") or "").strip()
        linhas.append("*** CLIENTE NAO ESTA MAIS NESTE ENDERECO ***")
        if desfecho:
            linhas.append("Desfecho: %s" % desfecho)
        if desfecho == C.DESFECHO_PENDENTE:
            linhas.append("A busca do endereco novo ficou com o representante. "
                          "Nao corrija nada ainda - aguarde o retorno dele.")

    atual = str(extra.get("cadastro_atual") or "").strip()
    if atual:
        linhas.append("Hoje no sistema: %s" % atual)

    for item in marcadas:
        chave = C.CAMPO_POR_MUDANCA.get(item)
        if not chave:
            continue
        valor = str(extra.get(chave) or "").strip()
        if valor:
            linhas.append("%s -> %s" % (item, valor))

    quem = str(extra.get("quem_informou") or "").strip()
    if quem:
        linhas.append("Informado por: %s" % quem)

    cabecalho = "\n".join(linhas)
    return (cabecalho + "\n\n" + relato) if cabecalho else relato


def _dono_ocorrencia(tipo, ficha):
    """Ocorrencia sem dono nao e cobrada de ninguem."""
    escolhido = texto_limitado(ficha, "prox_responsavel", C.LIMITES_TEXTO)
    if escolhido:
        return escolhido
    escolhido = texto_limitado(ficha, "encaminhado_para", C.LIMITES_TEXTO)
    if escolhido:
        return escolhido
    return C.RESPONSAVEL_CADASTRO if tipo == "cadastro" else None


def proxima_ocorrencia(db, agora_fn=None):
    from datetime import datetime, timezone
    ano = datetime.now(timezone.utc).strftime("%Y")
    row = db.execute(
        "INSERT INTO contador_ocorrencias (ano, ultimo) VALUES (%s, 1) "
        "ON CONFLICT (ano) DO UPDATE SET ultimo = contador_ocorrencias.ultimo + 1 "
        "RETURNING ultimo", (ano,)).fetchone()
    return numero_formatado(ano, row["ultimo"])


def _passageiro(exc):
    """Erro de infraestrutura passa; erro de dado nao.

    Conexao caida, banco frio, tempo esgotado: tentar de novo resolve. Dado
    invalido nunca vai entrar por mais que se insista, e ai segurar a ficha na
    fila so travaria tudo que vem depois dela.
    """
    try:
        import psycopg
        if isinstance(exc, (psycopg.OperationalError, psycopg.InterfaceError)):
            return True
    except Exception:
        pass
    return isinstance(exc, (TimeoutError, ConnectionError, OSError))


def salvar_anexos(db, uuid_ficha, lista, salvar_foto=None, agora=None):
    if salvar_foto is None:
        from rep_campo.infra import blob as _blob
        salvar_foto = _blob.salvar_foto
    if agora is None:
        from rep_campo.infra.relogio import agora as _agora
        agora = _agora
    if not isinstance(lista, list):
        return 0
    gravados = 0
    for i, anexo in enumerate(lista[:C.MAX_ANEXOS]):
        if not isinstance(anexo, dict):
            continue
        nome = salvar_foto("%s-anexo%d" % (uuid_ficha, i), anexo.get("foto"))
        if not nome:
            continue
        db.execute("INSERT INTO anexos (ficha_uuid, arquivo, tipo, descricao, criado_em)"
                   " VALUES (%s,%s,%s,%s,%s)",
                   (uuid_ficha, nome, str(anexo.get("tipo") or "")[:80] or None,
                    str(anexo.get("descricao") or "")[:300] or None, agora()))
        gravados += 1
    return gravados


def _respostas(ficha, etapa, nota):
    respostas = ficha.get("experiencia")
    if not isinstance(respostas, list):
        respostas = ([{"etapa": etapa, "nota": nota,
                       "comentario": ficha.get("exp_comentario")}]
                     if etapa and nota is not None else [])
    saida = []
    for resp in respostas[:12]:
        etapa_r = str(resp.get("etapa") or "")[:60]
        try:
            nota_r = int(resp.get("nota"))
        except (TypeError, ValueError):
            continue
        if not etapa_r or not 0 <= nota_r <= 10:
            continue
        saida.append({
            "etapa": etapa_r, "nota": nota_r,
            "comentario": str(resp.get("comentario") or "")[:1200] or None,
            "unidade": str(resp.get("unidade") or "")[:40] or None,
        })
    return saida


def _gravar_ficha(db, ficha, uuid_f, tipo, cliente_nome, usuario, foto_arq,
                  agora=None, salvar_foto=None):
    from rep_campo.dominio.visitas import (canal_valido, classificar_evidencia,
                                           local_valido, relato_curto, validar_nota)
    if agora is None:
        from rep_campo.infra.relogio import agora as _agora
        agora = _agora
    relato = (ficha.get("relato") or "").strip()[:C.LIMITES_TEXTO["relato"]]
    canal = canal_valido(ficha.get("canal"))
    local = local_valido(ficha.get("local_interacao"), canal)
    nivel = classificar_evidencia(
        bool(foto_arq),
        ficha.get("lat") is not None and ficha.get("lon") is not None,
        bool((ficha.get("proximo_passo") or "").strip()),
        canal=canal, relato=relato)
    if tipo == "cadastro":
        # a tela manda a lista marcada; a coluna guarda o texto que o gestor le
        marcadas = mudancas_marcadas(ficha.get("extra") or {})
        if marcadas:
            ficha = dict(ficha, problema_tipo=", ".join(marcadas))
        # busca em aberto nunca e visita sem pendencia: ela e a pendencia
        if busca_pendente(ficha.get("extra") or {}):
            ficha = dict(ficha, sem_pendencia=0)
    etapa = texto_limitado(ficha, "exp_etapa", C.LIMITES_TEXTO)
    metrica = metrica_para_etapa(etapa) if etapa else None
    nota = validar_nota(ficha.get("exp_nota"))

    with db.transaction():
        ocorrencia = (proxima_ocorrencia(db)
                      if tipo in C.TIPOS_COM_OCORRENCIA else None)
        db.execute("""
            INSERT INTO fichas (uuid, usuario_id, usuario_login, tipo, cliente_codigo,
                cliente_nome, prospect, municipio, objetivo, relato, proximo_passo,
                prox_responsavel, prox_data, encaminhado_para, lat, lon, precisao,
                criado_em_disp, recebido_em, foto_arquivo, extra_json,
                nivel_evidencia, conta_indicador, relato_curto, app_versao,
                problema_tipo, ocorrencia_num, ocorrencia_status,
                exp_etapa, exp_nota, exp_comentario, exp_metrica, sem_pendencia, canal,
                local_interacao)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            uuid_f, usuario["uid"], usuario["login"], tipo,
            str(ficha.get("cliente_codigo") or "")[:40] or None, cliente_nome,
            1 if ficha.get("prospect") else 0,
            texto_limitado(ficha, "municipio", C.LIMITES_TEXTO),
            texto_limitado(ficha, "objetivo", C.LIMITES_TEXTO), relato,
            texto_limitado(ficha, "proximo_passo", C.LIMITES_TEXTO),
            texto_limitado(ficha, "prox_responsavel", C.LIMITES_TEXTO),
            texto_limitado(ficha, "prox_data", C.LIMITES_TEXTO),
            texto_limitado(ficha, "encaminhado_para", C.LIMITES_TEXTO),
            num_float(ficha.get("lat")), num_float(ficha.get("lon")),
            num_float(ficha.get("precisao")),
            texto_limitado(ficha, "criado_em_disp", C.LIMITES_TEXTO),
            agora(), foto_arq,
            json.dumps(ficha.get("extra") or {}, ensure_ascii=False)[:C.MAX_EXTRA_JSON],
            nivel, 1 if (ficha.get("proximo_passo") or "").strip() else 0,
            relato_curto(relato),
            texto_limitado(ficha, "app_versao", C.LIMITES_TEXTO),
            texto_limitado(ficha, "problema_tipo", C.LIMITES_TEXTO),
            ocorrencia, "aberta" if ocorrencia else None,
            etapa, nota, texto_limitado(ficha, "exp_comentario", C.LIMITES_TEXTO), metrica,
            1 if ficha.get("sem_pendencia") else 0, canal, local,
        ))
        if ocorrencia:
            extra = ficha.get("extra") or {}
            db.execute("""
                INSERT INTO ocorrencias
                    (numero, aberta_em, aberta_por, setor, canal, cliente_codigo,
                     cliente_nome, municipio, tipo, descricao, pedido_nf, status,
                     responsavel, prazo, ficha_uuid, foto_arquivo)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'aberta',%s,%s,%s,%s)
                ON CONFLICT (numero) DO NOTHING
            """, (ocorrencia, agora(), usuario["login"],
                  C.SETOR_POR_TIPO.get(tipo, C.SETOR_PADRAO),
                  "Visita do representante",
                  str(ficha.get("cliente_codigo") or "")[:40] or None, cliente_nome,
                  texto_limitado(ficha, "municipio", C.LIMITES_TEXTO),
                  texto_limitado(ficha, "problema_tipo", C.LIMITES_TEXTO),
                  _descricao_ocorrencia(tipo, relato, extra),
                  str(extra.get("pedido_nf") or "")[:60] or None,
                  _dono_ocorrencia(tipo, ficha),
                  texto_limitado(ficha, "prox_data", C.LIMITES_TEXTO),
                  uuid_f, foto_arq))
        # Ficha de preco vira serie historica consultavel. Dentro do JSON o dado
        # existe mas nao se pergunta nada a ele.
        if tipo == "preco":
            extra_p = ficha.get("extra") or {}
            linhas_preco = dom_precos.linhas_de_preco(extra_p)
            if linhas_preco:
                cod = str(ficha.get("cliente_codigo") or "")[:40] or None
                cidade = texto_limitado(ficha, "municipio", C.LIMITES_TEXTO)
                rota = None
                if cod:
                    achado = db.execute(
                        "SELECT rota FROM clientes WHERE codigo = %s", (cod,)).fetchone()
                    rota = (achado or {}).get("rota")
                # apaga antes de gravar: a fila offline pode reenviar a mesma
                # ficha se a rede cair no meio, e a serie nao pode duplicar
                db.execute("DELETE FROM precos_concorrencia WHERE ficha_uuid = %s",
                           (uuid_f,))
                for l in linhas_preco:
                    db.execute("""
                        INSERT INTO precos_concorrencia
                            (ficha_uuid, coletado_em, usuario_login, concorrente,
                             item, preco, municipio, rota, cliente_codigo,
                             condicao_pagamento, prazo_entrega)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (uuid_f, agora(), usuario["login"], l["concorrente"],
                         l["item"], l["preco"], cidade, rota, cod,
                         str(extra_p.get("condicao_pagamento") or "")[:120] or None,
                         str(extra_p.get("prazo_entrega") or "")[:120] or None))

        for resp in _respostas(ficha, etapa, nota):
            db.execute("""INSERT INTO experiencia (ficha_uuid, cliente_codigo,
                cliente_nome, etapa, metrica, nota, comentario, unidade,
                registrado_em, usuario_login) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (uuid_f, str(ficha.get("cliente_codigo") or "")[:40] or None,
                 cliente_nome, resp["etapa"], metrica_para_etapa(resp["etapa"]),
                 resp["nota"], resp["comentario"], resp["unidade"],
                 agora(), usuario["login"]))
        cod = str(ficha.get("cliente_codigo") or "")[:40]
        achou = None
        if cod:
            achou = db.execute("""
                UPDATE viagem_clientes SET visitado = 1, ficha_uuid = %s, visitado_em = %s
                 WHERE visitado = 0 AND cliente_codigo = %s AND viagem_id IN (
                       SELECT id FROM viagens
                        WHERE status IN ('planejada','em_andamento')
                          AND (criada_por = %s OR responsavel = %s))
             RETURNING viagem_id
            """, (uuid_f, agora(), cod, usuario["login"], usuario["login"])).fetchone()
            if achou:
                db.execute("UPDATE fichas SET viagem_id = %s WHERE uuid = %s",
                           (achou["viagem_id"], uuid_f))

        # Cliente fora do roteiro - ou viagem sem roteiro nenhum - ainda assim
        # pertence aquela viagem se caiu dentro das datas dela. Sem isto o
        # relatorio da semana de Balsas dizia "0 fichas" com treze visitas
        # feitas: o vinculo so existia pelo cliente planejado, e nao havia
        # planejado. Relatorio que diz "13 visitas, sem plano para comparar"
        # informa; um que diz "0" mente.
        if not achou:
            db.execute("""
                UPDATE fichas SET viagem_id = (
                    SELECT id FROM viagens
                     WHERE status IN ('planejada','em_andamento')
                       AND (criada_por = %s OR responsavel = %s)
                       AND inicio IS NOT NULL AND fim IS NOT NULL
                       AND (fichas.recebido_em::timestamptz
                            AT TIME ZONE 'America/Sao_Paulo')::date
                           BETWEEN inicio::date AND fim::date
                     ORDER BY id DESC LIMIT 1)
                 WHERE uuid = %s AND viagem_id IS NULL
            """, (usuario["login"], usuario["login"], uuid_f))
        salvar_anexos(db, uuid_f, ficha.get("anexos"),
                      salvar_foto=salvar_foto, agora=agora)
    return ocorrencia


def receber_lote(db, fichas, usuario, salvar_foto=None, agora=None, logger=None,
                 avisar_cadastro=None):
    """Foto, relógio e aviso injetáveis. Padrão = adapters reais, para o web não mudar."""
    if salvar_foto is None:
        from rep_campo.infra import blob as _blob
        salvar_foto = _blob.salvar_foto
    if agora is None:
        from rep_campo.infra.relogio import agora as _agora
        agora = _agora
    if avisar_cadastro is None:
        from rep_campo.infra.alertas import alertar_cadastro as _alertar
        avisar_cadastro = _alertar
    aceitas, rejeitadas, ocorrencias, a_avisar = [], [], [], []
    for ficha in (fichas or [])[:50]:
        uuid_f = (ficha.get("uuid") or "").strip()
        tipo = (ficha.get("tipo") or "").strip()
        cliente_nome = (ficha.get("cliente_nome") or "").strip()[:200]
        if not uuid_f or tipo not in C.TIPOS or not cliente_nome:
            rejeitadas.append({"uuid": uuid_f[:64], "motivo": "campos_obrigatorios"})
            continue
        if not RE_UUID.match(uuid_f):
            rejeitadas.append({"uuid": uuid_f[:64], "motivo": "uuid_invalido"})
            continue
        if db.execute("SELECT 1 FROM fichas WHERE uuid = %s", (uuid_f,)).fetchone():
            aceitas.append(uuid_f)
            continue
        try:
            foto_arq = salvar_foto(uuid_f, ficha.get("foto"))
            ocorrencia = _gravar_ficha(db, ficha, uuid_f, tipo, cliente_nome,
                                       usuario, foto_arq,
                                       agora=agora, salvar_foto=salvar_foto)
        except Exception as exc:
            if logger is not None:
                logger.exception("ficha %s falhou", uuid_f)
            # A ficha pode ter entrado antes do erro. Foi o que aconteceu com o
            # Sipiao em 17/09: a ficha dele esta gravada e completa no banco, e
            # o app dizia "recusada". Perguntar ao banco antes de dar a noticia.
            try:
                if db.execute("SELECT 1 FROM fichas WHERE uuid = %s",
                              (uuid_f,)).fetchone():
                    aceitas.append(uuid_f)
                    continue
            except Exception:
                pass
            # Queda de conexao, banco frio, tempo esgotado: isso passa. Recusar
            # de vez faz o representante perder o que escreveu em campo por causa
            # de um solucao que ja teria dado certo no minuto seguinte.
            rejeitadas.append({"uuid": uuid_f[:64],
                               "motivo": "tente_de_novo" if _passageiro(exc)
                                         else "erro_ao_gravar"})
            continue
        if ocorrencia:
            ocorrencias.append({"uuid": uuid_f, "numero": ocorrencia})
            if tipo == "cadastro":
                extra = ficha.get("extra") or {}
                a_avisar.append({
                    "numero": ocorrencia,
                    "cliente": cliente_nome,
                    "cliente_codigo": ficha.get("cliente_codigo"),
                    "municipio": ficha.get("municipio"),
                    "o_que_mudou": ficha.get("problema_tipo"),
                    "cidade_nova": extra.get("cidade_nova"),
                    "sumiu": C.MUDANCA_SUMIU in mudancas_marcadas(extra),
                    "desfecho": extra.get("desfecho"),
                    "pendente_com_o_rep": busca_pendente(extra),
                    "aberta_por": usuario.get("nome") or usuario.get("login"),
                    "login": usuario.get("login"),
                    "descricao": _descricao_ocorrencia(tipo, ficha.get("relato") or "",
                                                       extra),
                })
        aceitas.append(uuid_f)
    db.commit()
    # So depois do commit: a ficha ja esta salva, entao o aviso nunca custa o
    # registro. Falha de e-mail vira log, nunca excecao para o representante.
    for dados in a_avisar:
        try:
            avisar_cadastro(dados)
        except Exception:
            if logger is not None:
                logger.exception("aviso de cadastro %s falhou", dados.get("numero"))
    return aceitas, rejeitadas, ocorrencias

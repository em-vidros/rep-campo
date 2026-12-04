#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unitários puros: sem banco, sem rede, sem Flask. `python3 -m pytest tests/ -q`."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_evidencia_forte_media_leve():
    from rep_campo.dominio.visitas import classificar_evidencia
    assert classificar_evidencia(True, True, False) == "forte"
    assert classificar_evidencia(False, True, True) == "media"
    assert classificar_evidencia(True, False, False) == "leve"
    assert classificar_evidencia(False, False, True) == "leve"


def test_validar_nota_limites():
    from rep_campo.dominio.visitas import validar_nota
    assert validar_nota("9") == 9
    assert validar_nota("") is None
    assert validar_nota(None) is None
    assert validar_nota("11") is None
    assert validar_nota("-1") is None
    assert validar_nota("abc") is None


def test_ciclo_por_praca():
    from rep_campo.dominio.cobertura import ciclo_do_municipio
    assert ciclo_do_municipio("Imperatriz/MA") == 90
    assert ciclo_do_municipio("Santa Inês/MA") == 120
    assert ciclo_do_municipio("Belém/PA") == 180
    assert ciclo_do_municipio("Balsas/MA") == 120


def test_chave_cidade_unica_fonte():
    from rep_campo.dominio import rotas_oficiais as r
    from rep_campo.dominio.texto import chave_cidade
    assert r._chave("Santa Inês/MA") == chave_cidade("Santa Inês/MA")
    assert r._chave("Gov. Newton Belo") == chave_cidade("Gov. Newton Belo")
    assert r.rota_da_cidade("Imperatriz") == "Imperatriz"
    assert r.e_da_base_itz("Imperatriz") is True


def test_curva_abc_pareto():
    from rep_campo.dominio.carteira import curva_abc
    clientes = [{"vol_12m": 80.0}, {"vol_12m": 15.0}, {"vol_12m": 5.0}, {"vol_12m": 0.0}]
    out = curva_abc(clientes)
    por_vol = {c["vol_12m"]: c["curva"] for c in out}
    assert por_vol[80.0] == "A"
    assert por_vol[5.0] == "C"
    assert por_vol[0.0] is None


def test_pontuar_prioriza_parado_e_ocorrencia():
    from rep_campo.dominio.sugestao import pontuar_cliente
    peso_alto, mot_alto = pontuar_cliente(
        {"dias_sem_comprar": 120, "vol_12m": 50000, "oc_abertas": 1,
         "pior_nota": 5, "curva": "A"}, None, 120)
    peso_baixo, mot_baixo = pontuar_cliente(
        {"dias_sem_comprar": 5, "vol_12m": 100, "oc_abertas": 0,
         "pior_nota": None, "curva": "C"}, 10, 120)
    assert peso_alto > peso_baixo
    assert any("sem comprar" in m for m in mot_alto)
    assert any("ocorrência" in m for m in mot_alto)


def test_metrica_por_etapa():
    from rep_campo.dominio.experiencia import indice_nps, metrica_para_etapa
    assert metrica_para_etapa("Relacionamento geral") == "nps"
    assert metrica_para_etapa("Preco e condicao") == "csat"
    assert metrica_para_etapa("etapa desconhecida") == "csat"
    assert indice_nps(7, 2, 10) == 50
    assert indice_nps(0, 0, 0) is None


def test_ocorrencia_numero_e_status():
    from rep_campo.dominio.ocorrencias import numero_formatado, numero_valido, status_valido
    assert numero_valido(numero_formatado("2026", 7)) is True
    assert numero_valido("lixo") is False
    assert status_valido("resolvida") is True
    assert status_valido("sumiu") is False


def test_foto_pura_recusa_invalida_sem_io():
    from rep_campo.infra.blob import salvar_foto_puro
    chamadas = []

    def gravar(nome, binario, tipo):
        chamadas.append(nome)
        return nome

    assert salvar_foto_puro("uuid-curto-demais-123", None, gravar) is None
    assert salvar_foto_puro("abcdefgh123", "sem-virgula", gravar) is None
    assert salvar_foto_puro("abcdefgh123", "data:image/png;base64,!!!", gravar) is None
    assert chamadas == []


def test_foto_pura_aceita_png():
    import base64
    from rep_campo.infra.blob import salvar_foto_puro
    png = base64.b64encode(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )).decode()
    gravados = {}

    def gravar(nome, binario, tipo):
        gravados["nome"] = nome
        gravados["tipo"] = tipo
        return nome

    nome = salvar_foto_puro("abcdefgh123", "data:image/png;base64," + png, gravar)
    assert nome == "abcdefgh123.png"
    assert gravados["tipo"] == "image/png"


def test_nome_foto_usa_regex_canonica():
    from rep_campo.dominio.texto import RE_NOME_FOTO
    from rep_campo.infra.blob import nome_foto_valido
    assert nome_foto_valido("abc-123.png") == bool(RE_NOME_FOTO.fullmatch("abc-123.png"))
    assert nome_foto_valido("../x.png") is False
    assert nome_foto_valido("foto.exe") is False


def test_receber_lote_com_fakes():
    from rep_campo.aplicacao import fichas as servico

    class FakeDB:
        def __init__(self):
            self.fichas = set()
            self.commits = 0

        def execute(self, query, params=None):
            q = " ".join(query.split())
            if q.startswith("SELECT 1 FROM fichas"):
                uuid = params[0]
                return _One({"1": 1} if uuid in self.fichas else None)
            if q.startswith("INSERT INTO fichas"):
                self.fichas.add(params[0])
                return _One(None)
            if "UPDATE viagem_clientes" in q:
                return _One(None)
            return _One(None)

        def commit(self):
            self.commits += 1

        def transaction(self):
            return _Tx()

    class _One:
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return self._row

    class _Tx:
        def __enter__(self):
            return None

        def __exit__(self, *a):
            return False

    db = FakeDB()
    fotos = {}
    aceitas, rejeitadas, _ = servico.receber_lote(
        db, [{"uuid": "abcdefgh123", "tipo": "comercial",
              "cliente_nome": "Cliente X"}],
        {"uid": 1, "login": "rep1"},
        salvar_foto=lambda u, d: fotos.setdefault(u, u + ".png"),
        agora=lambda: "2026-09-04T00:00:00+00:00")
    assert aceitas == ["abcdefgh123"]
    assert rejeitadas == []
    assert db.commits == 1

    aceitas2, _, _ = servico.receber_lote(
        db, [{"uuid": "abcdefgh123", "tipo": "comercial",
              "cliente_nome": "Cliente X"}],
        {"uid": 1, "login": "rep1"},
        salvar_foto=lambda u, d: u + ".png",
        agora=lambda: "2026-09-04T00:00:00+00:00")
    assert aceitas2 == ["abcdefgh123"]


def test_viagens_pode_acessar_e_aderencia():
    from rep_campo.aplicacao.viagens import aderencia, pode_acessar
    assert aderencia(0, 0) is None
    assert aderencia(4, 1) == 25
    assert pode_acessar({"criada_por": "a", "responsavel": "b"}, "a", False) is True
    assert pode_acessar({"criada_por": "a", "responsavel": "b"}, "c", False) is False
    assert pode_acessar({"criada_por": "a", "responsavel": "b"}, "c", True) is True


def test_ordenar_cobertura_nunca_visitado_primeiro():
    from rep_campo.aplicacao.viagens import ordenar_cobertura
    itens = [
        {"dias": 10, "vol_12m": 999999},
        {"dias": None, "vol_12m": 1},
        {"dias": 200, "vol_12m": 5},
    ]
    ordenar_cobertura(itens)
    assert itens[0]["dias"] is None
    assert itens[1]["dias"] == 200


def test_toda_visita_do_catalogo_tem_botao_na_tela():
    """O catalogo aceitava um tipo que a tela nao oferecia.

    Aconteceu em 30/10: a ficha de cadastro entrou no catalogo e no servidor,
    mas os botoes do index.html sao escritos a mao - o representante abria o
    app e o tipo novo simplesmente nao existia.
    """
    import re
    from rep_campo.dominio import catalogos as C
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "templates", "index.html"), encoding="utf-8") as fh:
        html = fh.read()
    na_tela = set(re.findall(r'data-tipo="([a-z]+)"', html))
    assert set(C.TIPOS) == na_tela, (
        "catalogo e tela divergem - so no catalogo: %s | so na tela: %s"
        % (sorted(set(C.TIPOS) - na_tela), sorted(na_tela - set(C.TIPOS))))


def test_campos_da_ficha_de_cadastro_batem_com_a_tela():
    """Catalogo e app.js tem de usar exatamente os mesmos ids de campo.

    CAMPO_POR_MUDANCA diz "o item Endereco preenche o campo endereco_novo".
    Se o app.js chamar esse campo de outro jeito, o item aparece marcado e o
    valor digitado nunca chega na ocorrencia - sem erro nenhum na tela.
    """
    import re
    from rep_campo.dominio import catalogos as C
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "static", "app.js"), encoding="utf-8") as fh:
        js = fh.read()
    bloco = js[js.index("  cadastro: ["):]
    bloco = bloco[:bloco.index("\n  ],")]
    ids_na_tela = set(re.findall(r"id: '([a-z_]+)'", bloco))

    esperados = set(C.CAMPO_POR_MUDANCA.values())
    faltando = esperados - ids_na_tela
    assert not faltando, "itens sem campo no app.js: %s" % sorted(faltando)

    # todo item da lista fechada precisa de um campo, menos o do cliente sumido,
    # que nao e um dado a corrigir e sim uma busca
    sem_campo = set(C.MUDANCAS_CADASTRO) - set(C.CAMPO_POR_MUDANCA) - {C.MUDANCA_SUMIU}
    assert not sem_campo, "itens sem campo definido no catalogo: %s" % sorted(sem_campo)

    for chave in ("mudanca_sumiu", "desfechos_sumiu", "campo_por_mudanca"):
        assert "CFG." + chave in js, "app.js nao usa CFG.%s" % chave


def test_bootstrap_entrega_o_que_a_tela_pede():
    """O que o app.js le de CFG tem de sair do bootstrap."""
    import re
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "static", "app.js"), encoding="utf-8") as fh:
        pedidos = set(re.findall(r"CFG\.([a-z_]+)", fh.read()))
    with open(os.path.join(raiz, "rep_campo", "web", "fichas.py"), encoding="utf-8") as fh:
        entregues = set(re.findall(r'"([a-z_]+)":', fh.read()))
    faltando = {p for p in pedidos if p not in entregues}
    assert not faltando, "app.js pede do CFG e o bootstrap nao manda: %s" % sorted(faltando)


def test_detalhe_da_ficha_mostra_o_que_o_rep_escreveu():
    """Campo preenchido na ficha tem de aparecer no resumo.

    O risco e o 'assunto' viviam dentro do extra_json e o resumo os reduzia a
    um emoji: o gestor lia "⚠️" sem saber do que se tratava.
    """
    from rep_campo.dominio import boletim as dom
    f = {"hora": "14:32", "usuario_login": "sipiao", "cliente_nome": "VIDRACARIA X",
         "municipio": "Imperatriz", "tipo": "comercial", "canal": "presencial",
         "objetivo": "apresentar laminado", "relato": "Cliente topou testar.",
         "proximo_passo": "enviar proposta", "prox_responsavel": "Marcia",
         "ocorrencia_num": "0042", "exp_nota": 5, "exp_comentario": "demorou",
         "risco": True, "oportunidade": True,
         "extra": {"assunto": "laminado", "risco_qual": "preco do concorrente",
                   "termometro": "5 - quente", "produto": "Engenharia"}}
    texto = "\n".join(dom.detalhe_da_ficha(f))
    for esperado in ("14:32", "Sipiao", "VIDRACARIA X", "Imperatriz", "laminado",
                     "Cliente topou testar", "preco do concorrente", "Engenharia",
                     "enviar proposta", "Marcia", "0042", "nota 5", "demorou",
                     "5 - quente"):
        assert esperado in texto, "o resumo perdeu %r" % esperado


def test_ficha_vazia_nao_gera_rotulo_sem_conteudo():
    """Ficha sem nada preenchido nao pode render 'Assunto:' vazio."""
    from rep_campo.dominio import boletim as dom
    linhas = dom.detalhe_da_ficha({"usuario_login": "islanno"})
    assert len(linhas) == 1, linhas
    for proibido in ("Assunto:", "Objetivo:", "Risco", "Ocorrencia", "nota"):
        assert proibido not in linhas[0]


def test_nota_zero_de_experiencia_nao_desaparece():
    """0 e falsy: um `if nota` esconderia justamente a pior avaliacao."""
    from rep_campo.dominio import boletim as dom
    linhas = dom.detalhe_da_ficha({"usuario_login": "x", "exp_nota": 0})
    assert any("nota 0" in l for l in linhas), linhas


def test_resumo_dividido_nunca_passa_do_limite_do_telegram():
    """Acima de 4096 o Telegram recusa a mensagem INTEIRA, nao corta.

    A reserva para a cabeca de continuacao e para o "(2 de 3)" tem de sair do
    teto de cada parte - com reserva fixa a parte 2 saia com 4104 e sumia.
    """
    from rep_campo.dominio import boletim as dom
    casos = ["", "uma linha so", "<b>cab</b>\n\n" + "z" * 9000,
             "<b>REP Campo</b> · terca-feira, 03/11/2026\n\n" + "\n\n".join(
                 "• v%d\n  %s" % (i, "x" * 200) for i in range(500))]
    for texto in casos:
        for parte in dom.partes(texto):
            assert len(parte) <= dom.LIMITE_TELEGRAM, len(parte)


def test_divisao_preserva_todas_as_fichas_inteiras():
    """Dividir no meio de uma ficha deixaria o relato sem dono."""
    from rep_campo.dominio import boletim as dom
    texto = "<b>REP Campo</b> · 27/11\n\n" + "\n\n".join(
        "• visita %d\n  relato da %d" % (i, i) for i in range(200))
    partes = dom.partes(texto)
    assert sum(p.count("relato da") for p in partes) == 200
    for p in partes[1:]:
        assert "(continuacao)" in p.split("\n")[0]


def test_local_da_interacao_aceita_o_lugar_que_o_rep_marcou():
    from rep_campo.dominio.visitas import local_valido
    assert local_valido("obra", "presencial") == "obra"
    assert local_valido("NOSSA_UNIDADE", "presencial") == "nossa_unidade"


def test_canal_remoto_manda_no_lugar_mesmo_se_a_tela_mandar_outro():
    """Telefone e ligacao, video e videoconferencia - nao se discute.

    Sem isto um valor velho preso no aparelho gravaria "almoco com o cliente"
    numa ficha de telefone, e a contagem de visitas na rua subiria sozinha.
    """
    from rep_campo.dominio.visitas import local_valido
    assert local_valido("refeicao", "telefone") == "ligacao"
    assert local_valido("obra", "video") == "videoconferencia"
    assert local_valido("", "telefone") == "ligacao"


def test_presencial_sem_lugar_fica_vazio_em_vez_de_chutar():
    """Preencher "loja do cliente" por omissao inventaria visita nao medida."""
    from rep_campo.dominio.visitas import local_valido
    assert local_valido("", "presencial") is None
    assert local_valido("bar do ze", "presencial") is None
    assert local_valido(None, "presencial") is None


def test_resumo_separa_rua_unidade_e_remoto():
    from datetime import date
    from rep_campo.dominio import boletim as dom
    fichas = [
        {"usuario_login": "sipiao", "cliente_nome": "A", "local_interacao": "obra"},
        {"usuario_login": "sipiao", "cliente_nome": "B", "local_interacao": "refeicao"},
        {"usuario_login": "islanno", "cliente_nome": "C", "local_interacao": "nossa_unidade"},
        {"usuario_login": "islanno", "cliente_nome": "D", "local_interacao": "ligacao"},
    ]
    t = dom.montar(date(2026, 12, 4),
                   {"fichas_do_dia": fichas, "total_do_dia": 4})
    assert "VISITAS NA RUA (2)" in t, t
    assert "ATENDIMENTO NAS NOSSAS UNIDADES (1)" in t
    assert "CONTATOS REMOTOS (1)" in t
    # a ordem importa: a rua vem primeiro, o remoto por ultimo
    assert t.index("VISITAS NA RUA") < t.index("ATENDIMENTO NAS NOSSAS")
    assert t.index("ATENDIMENTO NAS NOSSAS") < t.index("CONTATOS REMOTOS")


def test_ficha_antiga_sem_local_nao_entra_na_conta_de_visita_de_rua():
    """100+ fichas sao anteriores ao campo; contar como rua falsearia o numero."""
    from datetime import date
    from rep_campo.dominio import boletim as dom
    t = dom.montar(date(2026, 12, 4),
                   {"total_do_dia": 1,
                    "fichas_do_dia": [{"usuario_login": "x", "cliente_nome": "Z"}]})
    assert "SEM LOCAL INFORMADO (1)" in t, t
    assert "VISITAS NA RUA" not in t


def test_linha_da_ficha_mostra_o_lugar_no_lugar_do_canal():
    from rep_campo.dominio import boletim as dom
    linhas = dom.detalhe_da_ficha({"usuario_login": "x", "tipo": "comercial",
                                   "canal": "presencial", "local_interacao": "refeicao"})
    assert any("Almoco / cafe / restaurante" in l for l in linhas), linhas
    assert not any("presencial" in l for l in linhas), linhas

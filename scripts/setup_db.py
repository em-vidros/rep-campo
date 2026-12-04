#!/usr/bin/env python3
"""Cria o esquema do REP Campo no Postgres. Roda uma vez, do Mac.

    python3 scripts/setup_db.py

Le a DATABASE_URL do ambiente ou do .env ao lado. Pode rodar de novo sem medo:
tudo aqui e IF NOT EXISTS.

Este arquivo e o unico dono do esquema. O app nao cria mais tabela, porque no
Postgres o CREATE toma trava exclusiva e duas instancias frias subindo juntas se
travam uma na outra.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg

from rep_campo.config import carregar_env

TABELAS = [
    ("usuarios", """
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            login TEXT UNIQUE NOT NULL,
            nome TEXT NOT NULL,
            senha_hash TEXT NOT NULL,
            papel TEXT NOT NULL DEFAULT 'rep',
            base TEXT NOT NULL DEFAULT 'ITZ',
            ativo INTEGER NOT NULL DEFAULT 1,
            criado_em TEXT NOT NULL
        )"""),
    ("clientes", """
        CREATE TABLE IF NOT EXISTS clientes (
            codigo TEXT PRIMARY KEY,
            nome TEXT NOT NULL,
            cidade TEXT,
            rota TEXT,
            tabela TEXT,
            vendedor TEXT,
            vol_12m DOUBLE PRECISION DEFAULT 0,
            curva TEXT,
            base TEXT DEFAULT 'ITZ',
            origem TEXT,
            ativo INTEGER NOT NULL DEFAULT 1,
            atualizado_em TEXT
        )"""),
    ("viagens", """
        CREATE TABLE IF NOT EXISTS viagens (
            id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            nome TEXT NOT NULL,
            inicio TEXT,
            fim TEXT,
            rota TEXT,
            observacao TEXT,
            status TEXT NOT NULL DEFAULT 'planejada',
            criada_por TEXT NOT NULL,
            responsavel TEXT,
            criada_em TEXT NOT NULL
        )"""),
    ("rotas_cidades", """
        CREATE TABLE IF NOT EXISTS rotas_cidades (
            chave TEXT PRIMARY KEY,
            cidade TEXT NOT NULL,
            base TEXT,
            rota TEXT,
            tabela TEXT,
            atualizado_em TEXT NOT NULL
        )"""),
    ("viagem_clientes", """
        CREATE TABLE IF NOT EXISTS viagem_clientes (
            id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            viagem_id INTEGER NOT NULL
                REFERENCES viagens(id) ON DELETE CASCADE,
            cliente_codigo TEXT,
            cliente_nome TEXT NOT NULL,
            municipio TEXT,
            motivo TEXT,
            ordem INTEGER DEFAULT 0,
            visitado INTEGER NOT NULL DEFAULT 0,
            ficha_uuid TEXT,
            visitado_em TEXT
        )"""),
    ("experiencia", """
        CREATE TABLE IF NOT EXISTS experiencia (
            id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ficha_uuid TEXT NOT NULL,
            cliente_codigo TEXT,
            cliente_nome TEXT,
            etapa TEXT NOT NULL,
            metrica TEXT NOT NULL,
            nota INTEGER NOT NULL,
            comentario TEXT,
            unidade TEXT,
            registrado_em TEXT NOT NULL,
            usuario_login TEXT
        )"""),
    ("anexos", """
        CREATE TABLE IF NOT EXISTS anexos (
            id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ficha_uuid TEXT NOT NULL,
            arquivo TEXT NOT NULL,
            tipo TEXT,
            descricao TEXT,
            criado_em TEXT NOT NULL
        )"""),
    ("ocorrencias", """
        CREATE TABLE IF NOT EXISTS config_email (
            chave TEXT PRIMARY KEY,
            valor TEXT NOT NULL,
            atualizado_em TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS ocorrencias (
            numero TEXT PRIMARY KEY,
            aberta_em TEXT NOT NULL,
            aberta_por TEXT NOT NULL,
            setor TEXT NOT NULL DEFAULT 'Comercial',
            canal TEXT NOT NULL DEFAULT 'Visita do representante',
            cliente_codigo TEXT,
            cliente_nome TEXT NOT NULL,
            municipio TEXT,
            tipo TEXT,
            descricao TEXT,
            pedido_nf TEXT,
            status TEXT NOT NULL DEFAULT 'aberta',
            responsavel TEXT,
            prazo TEXT,
            ficha_uuid TEXT,
            foto_arquivo TEXT,
            resolucao TEXT,
            resolvida_em TEXT,
            resolvida_por TEXT
        )"""),
    ("fichas", """
        CREATE TABLE IF NOT EXISTS fichas (
            uuid TEXT PRIMARY KEY,
            usuario_id INTEGER NOT NULL,
            usuario_login TEXT NOT NULL,
            tipo TEXT NOT NULL,
            cliente_codigo TEXT,
            cliente_nome TEXT NOT NULL,
            prospect INTEGER NOT NULL DEFAULT 0,
            municipio TEXT,
            objetivo TEXT,
            relato TEXT,
            proximo_passo TEXT,
            prox_responsavel TEXT,
            prox_data TEXT,
            encaminhado_para TEXT,
            lat DOUBLE PRECISION,
            lon DOUBLE PRECISION,
            precisao DOUBLE PRECISION,
            criado_em_disp TEXT,
            recebido_em TEXT NOT NULL,
            foto_arquivo TEXT,
            extra_json TEXT,
            nivel_evidencia TEXT,
            conta_indicador INTEGER NOT NULL DEFAULT 0,
            relato_curto INTEGER NOT NULL DEFAULT 0,
            app_versao TEXT,
            problema_tipo TEXT,
            ocorrencia_num TEXT,
            ocorrencia_status TEXT,
            ocorrencia_fechada_em TEXT,
            exp_etapa TEXT,
            exp_nota INTEGER,
            exp_comentario TEXT,
            exp_metrica TEXT
        )"""),
    # O numero da ocorrencia sai daqui, nao de um SELECT MAX seguido de INSERT.
    # Duas instancias da Vercel gerando OC-2026-0007 ao mesmo tempo davam o mesmo
    # numero para clientes diferentes.
    ("contador_ocorrencias", """
        CREATE TABLE IF NOT EXISTS contador_ocorrencias (
            ano TEXT PRIMARY KEY,
            ultimo INTEGER NOT NULL DEFAULT 0
        )"""),
    # O freio de forca bruta vivia num dicionario do processo. Serverless troca de
    # processo entre requisicoes, entao o contador tem que morar no banco.
    ("tentativas_login", """
        CREATE TABLE IF NOT EXISTS tentativas_login (
            origem TEXT PRIMARY KEY,
            falhas INTEGER NOT NULL DEFAULT 0,
            ultima TIMESTAMPTZ NOT NULL
        )"""),
    # Recado do gestor para quem esta em campo. Sem cliente = recado geral do dia
    # a dia; com cliente = missao, que a sugestao de visitas e a ficha usam.
    ("recados", """
        CREATE TABLE IF NOT EXISTS recados (
            id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            criado_em TEXT NOT NULL,
            criado_por TEXT NOT NULL,
            criado_por_nome TEXT NOT NULL,
            para_login TEXT NOT NULL,
            texto TEXT NOT NULL,
            cliente_codigo TEXT,
            cliente_nome TEXT,
            prazo TEXT,
            status TEXT NOT NULL DEFAULT 'aberto',
            lido_em TEXT,
            concluido_em TEXT,
            resposta TEXT,
            ficha_uuid TEXT
        )"""),
    # Preco do concorrente, uma linha por item pesquisado. Sai da ficha do tipo
    # "preco" na hora em que ela e aceita: dentro do JSON da ficha o dado existe
    # mas nao se consulta - nao da para perguntar quanto o Globo cobrava em
    # Imperatriz em julho. Todos os valores em R$/m2.
    ("precos_concorrencia", """
        CREATE TABLE IF NOT EXISTS precos_concorrencia (
            id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            ficha_uuid TEXT NOT NULL,
            coletado_em TEXT NOT NULL,
            usuario_login TEXT NOT NULL,
            concorrente TEXT NOT NULL,
            item TEXT NOT NULL,
            preco NUMERIC(12,2) NOT NULL,
            municipio TEXT,
            rota TEXT,
            cliente_codigo TEXT,
            condicao_pagamento TEXT,
            prazo_entrega TEXT
        )"""),
]

INDICES = [
    "CREATE INDEX IF NOT EXISTS ix_vc_viagem ON viagem_clientes(viagem_id)",
    "CREATE INDEX IF NOT EXISTS ix_vc_cliente ON viagem_clientes(cliente_codigo)",
    # sem isto, dois toques no botao de montar roteiro inserem o cliente duas vezes
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_vc_viagem_cliente "
    "ON viagem_clientes(viagem_id, cliente_codigo) WHERE cliente_codigo IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_exp_ficha ON experiencia(ficha_uuid)",
    "CREATE INDEX IF NOT EXISTS ix_exp_metrica ON experiencia(metrica)",
    # a sugestao de visita busca a pior nota por cliente em toda chamada
    "CREATE INDEX IF NOT EXISTS ix_exp_cliente ON experiencia(cliente_codigo)",
    "CREATE INDEX IF NOT EXISTS ix_anexos_ficha ON anexos(ficha_uuid)",
    "CREATE INDEX IF NOT EXISTS ix_oc_status ON ocorrencias(status)",
    "CREATE INDEX IF NOT EXISTS ix_oc_cliente ON ocorrencias(cliente_codigo)",
    "CREATE INDEX IF NOT EXISTS ix_fichas_usuario ON fichas(usuario_login)",
    "CREATE INDEX IF NOT EXISTS ix_fichas_data ON fichas(recebido_em)",
    "CREATE INDEX IF NOT EXISTS ix_fichas_cliente ON fichas(cliente_codigo)",
    "CREATE INDEX IF NOT EXISTS ix_fichas_viagem ON fichas(viagem_id)",
    "CREATE INDEX IF NOT EXISTS ix_clientes_nome ON clientes(nome)",
    "CREATE INDEX IF NOT EXISTS ix_recados_para ON recados(para_login, status)",
    "CREATE INDEX IF NOT EXISTS ix_recados_cliente ON recados(cliente_codigo, status)",
    "CREATE INDEX IF NOT EXISTS ix_precos_conc ON precos_concorrencia(concorrente, item)",
    "CREATE INDEX IF NOT EXISTS ix_precos_data ON precos_concorrencia(coletado_em)",
    "CREATE INDEX IF NOT EXISTS ix_precos_ficha ON precos_concorrencia(ficha_uuid)",
]


# Colunas acrescentadas depois da primeira versao. ADD COLUMN IF NOT EXISTS e
# idempotente no Postgres, entao roda junto com o resto sem quebrar.
COLUNAS = [
    # a ficha guarda de qual viagem ela veio; NULL = visita avulsa, tipica da
    # cidade onde o representante mora, que nao precisa de plano de rota
    "ALTER TABLE fichas ADD COLUMN IF NOT EXISTS viagem_id INTEGER",
    # quem parou de comprar e o cliente mais urgente de visitar. Sem a data da
    # ultima compra, nao da para distinguir de quem nunca comprou.
    "ALTER TABLE clientes ADD COLUMN IF NOT EXISTS ultima_compra DATE",
    "ALTER TABLE clientes ADD COLUMN IF NOT EXISTS pedidos_12m INTEGER",
    # plano de visita local nao e viagem: mesma estrutura, sem estrada
    "ALTER TABLE viagens ADD COLUMN IF NOT EXISTS tipo TEXT DEFAULT 'viagem'",
    # preco tambem entra pela tela do representante, sem visita nenhuma: ele
    # descobre por telefone, por proposta que o cliente mostrou, por conversa
    "ALTER TABLE precos_concorrencia ALTER COLUMN ficha_uuid DROP NOT NULL",
    "ALTER TABLE precos_concorrencia ADD COLUMN IF NOT EXISTS origem TEXT DEFAULT 'ficha'",
    "ALTER TABLE precos_concorrencia ADD COLUMN IF NOT EXISTS escopo TEXT",
    # condicao especial de pagamento vira observacao livre: "28/35/42 so acima
    # de 50 m2" nao cabe num campo de condicao
    "ALTER TABLE precos_concorrencia ADD COLUMN IF NOT EXISTS observacao TEXT",
    # visita de relacionamento pode terminar sem pendencia nenhuma, e isso e
    # resposta legitima. Separa "nao havia o que fazer" de "esqueceu de escrever"
    "ALTER TABLE fichas ADD COLUMN IF NOT EXISTS sem_pendencia INTEGER DEFAULT 0",
    # Cliente planejado que nao foi visitado: o motivo fica registrado. Sem
    # justificativa escrita ele conta contra a aderencia - e o que separa o
    # imprevisto real ("cliente fechado", "estrada interditada") da desculpa.
    "ALTER TABLE viagem_clientes ADD COLUMN IF NOT EXISTS justificativa TEXT",
    "ALTER TABLE viagem_clientes ADD COLUMN IF NOT EXISTS justificado_em TEXT",
    # por onde a interacao aconteceu: presencial, video chamada ou telefone
    "ALTER TABLE fichas ADD COLUMN IF NOT EXISTS canal TEXT DEFAULT 'presencial'",
    # onde a interacao aconteceu (04/12/2026). Sem DEFAULT: ficha antiga fica
    # NULL e o resumo a mostra como "sem local informado" em vez de inventar
    # que foi na loja do cliente.
    "ALTER TABLE fichas ADD COLUMN IF NOT EXISTS local_interacao TEXT",
]


def main():
    carregar_env()
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL nao definida. Ponha no .env ou no ambiente.")
        return 1

    with psycopg.connect(url, autocommit=True) as con:
        for nome, ddl in TABELAS:
            con.execute(ddl)
            print("tabela", nome)
        for ddl in COLUNAS:
            con.execute(ddl)
        print(len(COLUNAS), "coluna(s) conferida(s)")
        for ddl in INDICES:
            con.execute(ddl)
        print(len(INDICES), "indices")

        faltando = [n for n, _ in TABELAS if not con.execute(
            "SELECT to_regclass(%s) IS NOT NULL", ("public." + n,)).fetchone()[0]]
        assert not faltando, "nao criou: %s" % faltando
        print("pronto:", len(TABELAS), "tabelas no Neon")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""
Mostra quem conversou com o bot do REP Campo e, se pedido, grava os chat_id
na configuracao do boletim diario.

Por que existe: o Telegram nao deixa o bot escrever para quem nunca o abriu.
Cada gerente precisa apertar Iniciar no bot uma vez; so depois o chat_id dela
aparece aqui. Pegar o numero a mao, um por um, dava erro de digitacao.

Uso:  python scripts/coletar_chats_telegram.py            # so lista
      python scripts/coletar_chats_telegram.py --gravar    # lista e cadastra
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg

from rep_campo.config import carregar_env


def quem_falou(token):
    """chat_id -> nome, na ordem em que apareceram."""
    url = "https://api.telegram.org/bot%s/getUpdates?limit=100" % token
    dados = json.load(urllib.request.urlopen(url, timeout=20))
    achados = {}
    for upd in dados.get("result", []):
        msg = upd.get("message") or upd.get("my_chat_member") or {}
        chat = msg.get("chat") or {}
        cid = chat.get("id")
        if not cid:
            continue
        nome = " ".join(x for x in (chat.get("first_name"),
                                    chat.get("last_name")) if x)
        achados[str(cid)] = nome or chat.get("title") or "?"
    return achados


def main():
    carregar_env()
    from rep_campo.infra import email as mod_email
    token = mod_email.conf("TELEGRAM_BOT_TOKEN")
    if not token:
        print("[--] TELEGRAM_BOT_TOKEN nao configurado.")
        sys.exit(1)

    atuais = mod_email.destinatarios("TELEGRAM_CHAT_ID")
    achados = quem_falou(token)
    if not achados:
        print("[!!] Ninguem novo falou com o bot nas ultimas 24h.")
        print("     O Telegram guarda as mensagens por 24h: se a gerente")
        print("     apertou Iniciar ha mais tempo, pede para mandar 'oi'.")

    novos = []
    for cid, nome in achados.items():
        marca = "ja recebe" if cid in atuais else "NOVO"
        print("  %-14s %-28s %s" % (cid, nome, marca))
        if cid not in atuais:
            novos.append(cid)

    print("\nRecebem hoje: %s" % (", ".join(atuais) or "ninguem"))
    if not novos:
        print("Nada a acrescentar.")
        return
    if "--gravar" not in sys.argv:
        print("Para cadastrar os %d novos, rode com --gravar" % len(novos))
        return

    final = atuais + novos
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as con:
        con.execute("""
            INSERT INTO config_email (chave, valor, atualizado_em)
            VALUES (%s,%s,%s)
            ON CONFLICT(chave) DO UPDATE SET
                valor=excluded.valor, atualizado_em=excluded.atualizado_em
        """, ("TELEGRAM_CHAT_ID", ",".join(final),
              datetime.now(timezone.utc).isoformat(timespec="seconds")))
    print("[OK] agora sao %d destinos: %s" % (len(final), ",".join(final)))


if __name__ == "__main__":
    main()

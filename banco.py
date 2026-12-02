# sqlite: pedidos e eventos (os eventos viram as métricas do painel e do #stats)
import json
import os
import sqlite3

import horarios

CAMINHO = os.getenv("DB_PATH", "jvs.db")


def conectar(caminho=None):
    con = sqlite3.connect(caminho or CAMINHO, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE IF NOT EXISTS pedidos (
            id INTEGER PRIMARY KEY, cliente TEXT, nome TEXT, tipo TEXT, endereco TEXT,
            ponto TEXT, pagamento TEXT, troco_para TEXT, observacoes TEXT, itens TEXT,
            subtotal TEXT, taxa TEXT, total TEXT, status TEXT DEFAULT 'novo', criado_em TEXT);
        CREATE TABLE IF NOT EXISTS eventos (
            id INTEGER PRIMARY KEY, cliente TEXT, tipo TEXT, dados TEXT, criado_em TEXT);
    """)
    return con


def _agora():
    return horarios.agora().replace(tzinfo=None).isoformat(timespec="seconds")


def salvar_pedido(con, **campos):
    campos["criado_em"] = _agora()
    colunas = ", ".join(campos)
    cur = con.execute(f"INSERT INTO pedidos ({colunas}) VALUES ({', '.join('?' * len(campos))})",
                      [str(v) if v is not None else None for v in campos.values()])
    con.commit()
    return cur.lastrowid


def pedido(con, pedido_id):
    return con.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()


def mudar_status(con, pedido_id, status):
    con.execute("UPDATE pedidos SET status = ? WHERE id = ?", (status, pedido_id))
    con.commit()


def pedidos_do_dia(con):
    hoje = horarios.agora().date().isoformat()
    return con.execute("SELECT * FROM pedidos WHERE criado_em LIKE ? ORDER BY id DESC", (hoje + "%",)).fetchall()


def registrar_evento(con, cliente, tipo, **dados):
    con.execute("INSERT INTO eventos (cliente, tipo, dados, criado_em) VALUES (?,?,?,?)",
                (str(cliente), tipo, json.dumps(dados, default=str), _agora()))
    con.commit()


def metricas(con, desde=""):
    def contar(tipo):
        return con.execute("SELECT COUNT(*) FROM eventos WHERE tipo = ? AND criado_em >= ?",
                           (tipo, desde)).fetchone()[0]

    clientes = con.execute("SELECT COUNT(DISTINCT cliente) FROM eventos WHERE tipo = 'mensagem_cliente' "
                           "AND criado_em >= ?", (desde,)).fetchone()[0]
    custo = sum(json.loads(d).get("custo_usd", 0.0) for (d,) in
                con.execute("SELECT dados FROM eventos WHERE tipo = 'uso_llm' AND criado_em >= ?", (desde,)))
    pedidos = con.execute("SELECT COUNT(*), COALESCE(SUM(CAST(total AS REAL)), 0) FROM pedidos "
                          "WHERE status != 'cancelado' AND criado_em >= ?", (desde,)).fetchone()
    return {
        "clientes": clientes,
        "respostas_enviadas": contar("resposta_enviada"),
        "audios": contar("audio_transcrito"),
        "pedidos": pedidos[0],
        "vendas": round(pedidos[1], 2),
        "transferencias": contar("transferencia"),
        "erros": contar("erro"),
        "custo_ia_usd": round(custo, 4),
    }

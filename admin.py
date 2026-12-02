# comandos que o dono manda pelo whatsapp dele pro número do bot
from decimal import Decimal

import banco
import catalogo
import horarios
from carrinho import brl

AJUDA = """Comandos da loja:
#pedidos - pedidos de hoje
#ok N - confirma o pedido N e avisa o cliente
#saiu N - avisa que saiu para entrega / está pronto para retirada
#cancelar N motivo - cancela e avisa o cliente
#r NUMERO mensagem - responde um cliente transferido
#bot NUMERO - devolve o cliente para o robô
#precos - recarrega a planilha de preços
#stats - números de hoje"""


# devolve uma lista de (destino, texto). destino None = responde pro próprio dono
def processar(texto, con, sessoes):
    partes = texto.strip().split(maxsplit=2)
    cmd = partes[0].lower()
    arg1 = partes[1] if len(partes) > 1 else ""
    resto = partes[2] if len(partes) > 2 else ""

    if cmd in ("#ajuda", "#help"):
        return [(None, AJUDA)]

    if cmd == "#pedidos":
        pedidos = banco.pedidos_do_dia(con)
        if not pedidos:
            return [(None, "Nenhum pedido hoje ainda.")]
        linhas = [f"#{p['id']} [{p['status']}] {p['nome']} - {brl(Decimal(p['total']))} - {p['tipo']}"
                  for p in pedidos]
        return [(None, "Pedidos de hoje:\n" + "\n".join(linhas))]

    if cmd in ("#ok", "#saiu", "#cancelar"):
        if not arg1.isdigit() or not (p := banco.pedido(con, int(arg1))):
            return [(None, "Pedido não encontrado. Use, por exemplo: #ok 12")]
        if cmd == "#ok":
            banco.mudar_status(con, p["id"], "confirmado")
            aviso = f"✅ Seu pedido #{p['id']} foi confirmado e já está sendo separado!"
        elif cmd == "#saiu":
            banco.mudar_status(con, p["id"], "saiu" if p["tipo"] == "entrega" else "pronto")
            aviso = (f"🛵 Seu pedido #{p['id']} saiu para entrega!" if p["tipo"] == "entrega"
                     else f"🛍️ Seu pedido #{p['id']} está pronto para retirada!")
        else:
            banco.mudar_status(con, p["id"], "cancelado")
            motivo = resto or "indisponibilidade"
            aviso = f"Seu pedido #{p['id']} foi cancelado ({motivo}). Qualquer dúvida, é só chamar."
        return [(p["cliente"], aviso), (None, f"Feito. Cliente avisado sobre o pedido #{p['id']}.")]

    if cmd == "#r":
        if not arg1 or not resto:
            return [(None, "Use: #r NUMERO mensagem")]
        return [(arg1, resto), (None, "Enviado.")]

    if cmd == "#bot":
        sessoes.pop(arg1, None)
        return [(arg1, "Obrigado pelo contato! Se precisar de mais alguma coisa, é só mandar mensagem 😊"),
                (None, "Cliente devolvido ao robô.")]

    if cmd == "#precos":
        produtos = catalogo.carregar(forcar=True)
        em_falta = [p.nome for p in produtos if not p.disponivel]
        return [(None, f"Planilha recarregada: {len(produtos)} produtos."
                       + (f"\nEm falta: {', '.join(em_falta)}" if em_falta else ""))]

    if cmd == "#stats":
        m = banco.metricas(con, horarios.agora().date().isoformat())
        return [(None,
                 f"📊 Hoje\nClientes: {m['clientes']}\nPedidos: {m['pedidos']} ({brl(Decimal(str(m['vendas'])))})\n"
                 f"Transferências: {m['transferencias']}\nÁudios: {m['audios']}\nErros: {m['erros']}\n"
                 f"Respostas enviadas: {m['respostas_enviadas']} (o WhatsApp dá 1.000 grátis por mês)\n"
                 f"Custo IA: US$ {m['custo_ia_usd']}")]

    return [(None, "Comando não reconhecido.\n\n" + AJUDA)]

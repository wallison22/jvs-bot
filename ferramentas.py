# ferramentas que a ia pode chamar. preço e total sempre saem daqui
import difflib
import time
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_DOWN, Decimal

import banco
import catalogo
import config
import horarios
from carrinho import Carrinho, brl, fmt_qtd


@dataclass
class Sessao:
    cliente: str  # wa_id
    nome_perfil: str = ""
    historico: list = field(default_factory=list)
    carrinho: Carrinho = field(default_factory=Carrinho)
    transferida: bool = False
    avisos_dono: list = field(default_factory=list)
    ultimo_uso: float = field(default_factory=time.time)
    pedidos: set = field(default_factory=set)
    # trava de confirmação: guarda em qual mensagem o resumo foi mostrado e como estava o carrinho
    turno: int = 0
    resumo_turno: int | None = None
    resumo_assinatura: str = ""


def _assinatura(s, tipo):
    itens = sorted((n, str(i.quantidade)) for n, i in s.carrinho.itens.items())
    return f"{tipo}|{itens}"


def _f(nome, descricao, props=None, obrigatorios=None):
    return {"type": "function", "function": {
        "name": nome, "description": descricao,
        "parameters": {"type": "object", "properties": props or {}, "required": obrigatorios or []}}}


FERRAMENTAS = [
    _f("buscar_produtos", "Procura produtos pelo nome e retorna preço, unidade e se tem hoje.",
       {"termo": {"type": "string"}}, ["termo"]),
    _f("listar_categoria", "Lista os produtos disponíveis de uma categoria. Sem categoria, lista as categorias.",
       {"categoria": {"type": "string"}}),
    _f("adicionar_item", "Adiciona um produto ao carrinho. Use o nome do produto e a quantidade na unidade "
       "de venda (kg aceita decimais, ex.: 0.5; outras unidades são inteiras). Se o cliente pedir um valor "
       "em reais (ex.: '5 reais de tomate'), mande valor_reais em vez de quantidade: o sistema calcula o peso.",
       {"produto": {"type": "string"}, "quantidade": {"type": "number"}, "valor_reais": {"type": "number"}},
       ["produto"]),
    _f("remover_item", "Remove um produto do carrinho (ou só parte da quantidade).",
       {"produto": {"type": "string"}, "quantidade": {"type": "number"}}, ["produto"]),
    _f("ver_carrinho", "Mostra o carrinho com totais. Informe tipo_entrega quando souber, para incluir a taxa.",
       {"tipo_entrega": {"type": "string", "enum": ["entrega", "retirada"]}}),
    _f("finalizar_pedido", "Registra o pedido e avisa a loja. Só chame depois de mostrar o resumo final "
       "e o cliente confirmar.",
       {"nome": {"type": "string"},
        "tipo_entrega": {"type": "string", "enum": ["entrega", "retirada"]},
        "endereco": {"type": "string", "description": "Rua, número, bairro e referência (entrega)."},
        "ponto_retirada": {"type": "string", "enum": list(config.PONTOS)},
        "pagamento": {"type": "string", "enum": list(config.FORMAS_PAGAMENTO)},
        "troco_para": {"type": "number", "description": "Se pagar em dinheiro e precisar de troco."},
        "observacoes": {"type": "string"}},
       ["nome", "tipo_entrega", "pagamento"]),
    _f("transferir_para_atendente", "Passa a conversa para uma pessoa da loja.",
       {"motivo": {"type": "string"},
        "resumo": {"type": "string", "description": "O que o cliente quer e o que já foi feito."}},
       ["motivo", "resumo"]),
]


def _produto_info(p):
    return {"produto": p.nome, "preco": f"{brl(p.preco)}/{p.unidade}", "unidade": p.unidade,
            "disponivel": p.disponivel}


# retorna (produto, erro)
def _resolver(termo):
    achados = catalogo.buscar(termo)
    if not achados:
        return None, {"erro": f"Não encontrei '{termo}'. Pergunte ao cliente se é outro nome ou ofereça buscar."}
    if len(achados) == 1 or catalogo.normalizar(achados[0].nome) == catalogo.normalizar(termo):
        return achados[0], None
    return None, {"ambiguo": True, "pergunte_qual": [_produto_info(p) for p in achados]}


def _parecidas(a, b):
    return a == b or (len(a) >= 4 and b.startswith(a)) or \
        (len(a) >= 5 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8)


# a ia já colocou cebola sozinha pra bater os R$ 20 e já tirou coentro quando o cliente disse
# "não quero mais nada". só deixo mexer no que o cliente falou, ou no que foi oferecido na
# última resposta e ele aceitou. retorna o motivo da recusa, ou None se pode
def recusa_item(s, termo, remover=False):
    p, _ = _resolver(termo)
    palavras = {t for t in catalogo.tokens(p.nome if p else termo) if len(t) >= 3}
    do_cliente = [m.get("content") or "" for m in s.historico if m.get("role") == "user"]
    textos = do_cliente[-1:] if remover else do_cliente  # pra tirar, tem que ser na mensagem de agora
    for m in reversed(s.historico):
        if m.get("role") == "assistant" and not m.get("tool_calls") and not m.get("_correcao"):
            textos.append(m.get("content") or "")
            break
    ditas = {t for texto in textos for t in catalogo.tokens(texto)}
    citadas = {w for w in palavras if any(_parecidas(w, t) for t in ditas)}
    if not citadas:
        if remover:
            return "O cliente não pediu para tirar esse produto. Não mexa no carrinho sem ele pedir."
        return "O cliente não pediu esse produto. NUNCA adicione itens por conta própria. " \
               "Sugira produtos e só adicione o que ele aceitar."
    # falou só "banana" e tem prata e nanica: tem que perguntar qual
    if p and not remover and citadas != palavras and all(len(catalogo.buscar(w)) > 1 for w in citadas):
        return "O cliente não disse qual opção quer. Pergunte qual, mostrando as opções com preço."
    return None


# respostas prontas pra quando a ia erra duas vezes seguidas
def mensagem_pedido(r):
    linhas = [f"Pedido *#{r['numero_pedido']}* registrado! ✅", f"Total: *{r['total']}*",
              f"Pagamento: {r['pagamento']}", r["prazo"]]
    if r.get("chave_pix"):
        linhas.append(f"Chave Pix: {r['chave_pix']}\n{r.get('instrucao_pix', '')}".strip())
    elif r["pagamento"].lower().startswith("pix"):
        linhas.append("A loja vai te mandar a chave Pix em seguida.")
    if r.get("aviso_peso"):
        linhas.append(r["aviso_peso"])
    return "\n".join(linhas)


def mensagem_carrinho(s):
    c = s.carrinho
    linhas = ["Seu pedido até agora:", c.texto(False)]
    if c.aviso_entrega():
        linhas.append(c.aviso_entrega() + " Quer acrescentar algum item?")
    linhas.append("Me diga como quer continuar 😊")
    return "\n".join(linhas)


def executar(nome, args, s, con, agora: datetime | None = None):
    agora = agora or horarios.agora()

    if nome == "buscar_produtos":
        achados = catalogo.buscar(args.get("termo", ""))
        return {"produtos": [_produto_info(p) for p in achados]} if achados else \
            {"produtos": [], "mensagem": "Nada encontrado com esse nome."}

    if nome == "listar_categoria":
        cat = args.get("categoria")
        if not cat:
            return {"categorias": catalogo.categorias()}
        return {"categoria": cat, "produtos": [_produto_info(p) for p in catalogo.da_categoria(cat)]}

    if nome == "adicionar_item":
        p, erro = _resolver(args.get("produto", ""))
        if erro:
            return erro
        qtd = args.get("quantidade", 1)
        if args.get("valor_reais"):
            # "5 reais de tomate": a conta do peso é aqui, não na ia
            if not p.fracionado:
                return {"erro": f"{p.nome} é vendido por {p.unidade}. Pergunte quantas unidades o cliente quer."}
            qtd = (Decimal(str(args["valor_reais"])) / p.preco).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
            if qtd <= 0:
                return {"erro": f"Valor muito baixo para {p.nome}."}
        msg = s.carrinho.adicionar(p, qtd)
        if msg:
            return {"erro": msg}
        r = {"ok": True, "adicionado": p.nome, "carrinho": s.carrinho.resumo()}
        if args.get("valor_reais"):
            r["quantidade_calculada"] = fmt_qtd(Decimal(str(qtd)), p.unidade)
        return r

    if nome == "remover_item":
        p, erro = _resolver(args.get("produto", ""))
        if erro:
            return erro
        if not s.carrinho.remover(p.nome, args.get("quantidade")):
            return {"erro": f"{p.nome} não está no carrinho."}
        return {"ok": True, "carrinho": s.carrinho.resumo()}

    if nome == "ver_carrinho":
        if not s.carrinho.itens:
            return {"carrinho_vazio": True}
        tipo = args.get("tipo_entrega")
        if tipo in ("entrega", "retirada"):
            nova = _assinatura(s, tipo)
            # se mostrar o mesmo resumo de novo não zera a trava (senão o "pode fechar" nunca fecha)
            if s.resumo_turno is None or nova != s.resumo_assinatura:
                s.resumo_turno, s.resumo_assinatura = s.turno, nova
        r = s.carrinho.resumo(None if tipo is None else tipo == "entrega")
        if tipo == "entrega" and "aviso_entrega" in r:
            # só no prompt ela esquecia de sugerir
            r["o_que_fazer"] = ("Avise que ficou abaixo da entrega grátis, sugira 2 ou 3 produtos com preço "
                                "(busque antes) e pergunte se ele quer completar ou pagar a taxa. "
                                "Se ele já recusou, siga com a taxa.")
        return r

    if nome == "finalizar_pedido":
        c = s.carrinho
        if not c.itens:
            return {"erro": "Carrinho vazio."}
        tipo = args.get("tipo_entrega")
        entrega = tipo == "entrega"
        endereco = (args.get("endereco") or "").strip()
        ponto = args.get("ponto_retirada") if not entrega else config.PONTO_ENTREGAS
        pagamento = args.get("pagamento")
        nome_cliente = (args.get("nome") or s.nome_perfil or "").strip()
        faltando = []
        if not nome_cliente:
            faltando.append("nome")
        if tipo not in ("entrega", "retirada"):
            faltando.append("se é entrega ou retirada")
        if entrega and len(endereco) < 8:
            faltando.append("endereço completo com bairro e referência")
        if not entrega and ponto not in config.PONTOS:
            faltando.append("em qual loja vai retirar")
        if pagamento not in config.FORMAS_PAGAMENTO:
            faltando.append("forma de pagamento")
        if faltando:
            return {"erro": "Falta: " + ", ".join(faltando)}
        # o cliente tem que ter visto o resumo numa mensagem anterior, e o carrinho não pode ter mudado
        if (s.resumo_turno is None or s.resumo_turno >= s.turno
                or s.resumo_assinatura != _assinatura(s, tipo)):
            return {"erro": "Ainda não pode finalizar. Chame ver_carrinho com o tipo_entrega, mostre o resumo "
                            "ao cliente e espere ele confirmar na próxima mensagem."}

        troco = args.get("troco_para")
        pedido_id = banco.salvar_pedido(
            con, cliente=s.cliente, nome=nome_cliente, tipo=tipo, endereco=endereco or None,
            ponto=ponto, pagamento=pagamento, troco_para=troco,
            observacoes=args.get("observacoes"), itens=c.texto(entrega),
            subtotal=c.subtotal, taxa=c.taxa(entrega), total=c.total(entrega))
        banco.registrar_evento(con, s.cliente, "pedido_criado", pedido=pedido_id, total=str(c.total(entrega)))

        loja = config.PONTOS[ponto]
        aberto = horarios.aberto(ponto, agora)
        if entrega:
            prazo = "Vamos separar e sair para entrega." if aberto else \
                f"A loja está fechada agora; o pedido será separado quando abrirmos ({horarios.proxima_abertura(ponto, agora)})."
        else:
            prazo = f"Retirada na {loja['nome']} ({loja['endereco']})." + \
                ("" if aberto else f" A loja abre {horarios.proxima_abertura(ponto, agora)}.")

        pag_txt = config.FORMAS_PAGAMENTO[pagamento] + (f" (troco para {brl(Decimal(str(troco)))})"
                                                        if pagamento == "dinheiro" and troco else "")
        s.avisos_dono.append("\n".join(filter(None, [
            f"🛒 NOVO PEDIDO #{pedido_id}",
            f"Cliente: {nome_cliente} (wa.me/{s.cliente})",
            f"{'🛵 ENTREGA: ' + endereco if entrega else '🏪 RETIRADA: ' + loja['nome']}",
            f"Pagamento: {pag_txt}",
            c.texto(entrega),
            f"Obs.: {args['observacoes']}" if args.get("observacoes") else "",
            "",
            f"Responda #ok {pedido_id} para confirmar, #saiu {pedido_id} quando sair/estiver pronto "
            f"ou #cancelar {pedido_id} motivo.",
        ])))
        resposta = {"ok": True, "numero_pedido": pedido_id, "total": brl(c.total(entrega)),
                    "prazo": prazo, "pagamento": pag_txt}
        if pagamento == "pix" and config.CHAVE_PIX:
            resposta["chave_pix"] = config.CHAVE_PIX
            resposta["instrucao_pix"] = "Envie o comprovante aqui na conversa."
        if c.tem_item_por_peso:
            resposta["aviso_peso"] = "O valor final pode variar um pouco conforme a pesagem."
        s.carrinho = Carrinho()
        s.resumo_turno, s.resumo_assinatura = None, ""
        s.pedidos.add(str(pedido_id))
        return resposta

    if nome == "transferir_para_atendente":
        s.transferida = True
        carrinho = s.carrinho.texto(False) if s.carrinho.itens else "vazio"
        s.avisos_dono.append("\n".join([
            "🙋 CLIENTE QUER FALAR COM ATENDENTE",
            f"Cliente: {s.nome_perfil or '-'} (wa.me/{s.cliente})",
            f"Motivo: {args.get('motivo', '-')}",
            f"Resumo: {args.get('resumo', '-')}",
            f"Carrinho: {carrinho}",
            "",
            f"Responda com: #r {s.cliente} sua mensagem",
            f"Devolva ao robô com: #bot {s.cliente}",
        ]))
        banco.registrar_evento(con, s.cliente, "transferencia", motivo=args.get("motivo"))
        return {"ok": True, "mensagem": "Transferido. Avise que alguém da loja vai responder em breve."}

    return {"erro": f"Ferramenta desconhecida: {nome}"}

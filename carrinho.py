# todo cálculo de valor fica aqui, a ia só repete o que sai daqui
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

import config
from catalogo import Produto

CENTAVO = Decimal("0.01")
QTD_MAXIMA_ITEM = Decimal("50")


def arredondar(v):
    return v.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def brl(v):
    texto = f"{arredondar(v):,.2f}"
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_qtd(qtd, unidade):
    n = f"{qtd.normalize():f}".replace(".", ",")
    return f"{n} {unidade}"


@dataclass
class Item:
    produto: Produto
    quantidade: Decimal

    @property
    def total(self):
        return arredondar(self.produto.preco * self.quantidade)


@dataclass
class Carrinho:
    itens: dict = field(default_factory=dict)

    # retorna a mensagem de erro, ou None se deu certo
    def adicionar(self, produto, quantidade):
        try:
            qtd = Decimal(str(quantidade).replace(",", "."))
        except Exception:
            return "Quantidade inválida."
        if not produto.disponivel:
            return f"{produto.nome} está em falta hoje."
        if qtd <= 0:
            return "A quantidade precisa ser maior que zero."
        if not produto.fracionado and qtd != qtd.to_integral_value():
            return f"{produto.nome} é vendido por {produto.unidade}; use um número inteiro."
        atual = self.itens.get(produto.nome)
        nova = (atual.quantidade if atual else Decimal(0)) + qtd
        if nova > QTD_MAXIMA_ITEM:
            return "Quantidade muito grande para pedido pelo robô. Transfira para um atendente."
        self.itens[produto.nome] = Item(produto, nova.quantize(Decimal("0.001")).normalize())
        return None

    def remover(self, nome, quantidade=None):
        item = self.itens.get(nome)
        if not item:
            return False
        if quantidade is None:
            del self.itens[nome]
            return True
        nova = item.quantidade - Decimal(str(quantidade).replace(",", "."))
        if nova <= 0:
            del self.itens[nome]
        else:
            item.quantidade = nova.normalize()
        return True

    @property
    def subtotal(self):
        return sum((i.total for i in self.itens.values()), Decimal("0.00"))

    @property
    def tem_item_por_peso(self):
        return any(i.produto.fracionado for i in self.itens.values())

    def taxa(self, entrega):
        if not entrega:
            return Decimal("0.00")
        return config.TAXA_ENTREGA if self.falta_para_entrega_gratis() == 0 else config.TAXA_ENTREGA_PEQUENA

    def total(self, entrega):
        return self.subtotal + self.taxa(entrega)

    def falta_para_entrega_gratis(self):
        return max(config.ENTREGA_GRATIS_A_PARTIR - self.subtotal, Decimal("0.00"))

    def aviso_entrega(self):
        falta = self.falta_para_entrega_gratis()
        if falta == 0:
            return None
        return (f"Faltam {brl(falta)} para a entrega grátis (a partir de {brl(config.ENTREGA_GRATIS_A_PARTIR)}). "
                f"Se não completar, a entrega custa {brl(config.TAXA_ENTREGA_PEQUENA)}. "
                "Retirada na loja é grátis.")

    # entrega=None quando o cliente ainda não disse se é entrega ou retirada
    def resumo(self, entrega=None):
        r = {
            "itens": [{"produto": i.produto.nome, "quantidade": fmt_qtd(i.quantidade, i.produto.unidade),
                       "preco_unitario": f"{brl(i.produto.preco)}/{i.produto.unidade}", "total": brl(i.total)}
                      for i in self.itens.values()],
            "subtotal": brl(self.subtotal),
        }
        if entrega is not None:
            r["taxa_entrega"] = brl(self.taxa(entrega))
            r["total"] = brl(self.total(entrega))
        if entrega is not False and self.aviso_entrega():
            r["aviso_entrega"] = self.aviso_entrega()  # já vai pronto pra ia não fazer a conta
        if self.tem_item_por_peso:
            r["aviso_peso"] = "Itens vendidos por kg podem variar um pouco no valor final, conforme a pesagem."
        return r

    def texto(self, entrega):
        linhas = [f"• {fmt_qtd(i.quantidade, i.produto.unidade)} {i.produto.nome}: {brl(i.total)}"
                  for i in self.itens.values()]
        linhas.append(f"Subtotal: {brl(self.subtotal)}")
        if entrega and self.taxa(True) > 0:
            linhas.append(f"Taxa de entrega: {brl(self.taxa(True))}")
        linhas.append(f"Total: {brl(self.total(entrega))}" + (" (aprox., itens por peso)" if self.tem_item_por_peso else ""))
        return "\n".join(linhas)

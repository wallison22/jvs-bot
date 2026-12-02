# dados da loja, mudar aqui quando algo mudar
import os
from decimal import Decimal

NOME_LOJA = "JVS Frutas e Verduras"
CIDADE = "Itapipoca-CE"
FUSO = "America/Fortaleza"

# entrega grátis a partir de R$ 20, abaixo disso cobra R$ 6. retirada é sempre grátis
ENTREGA_GRATIS_A_PARTIR = Decimal(os.getenv("ENTREGA_GRATIS_A_PARTIR", "20.00"))
TAXA_ENTREGA = Decimal(os.getenv("TAXA_ENTREGA", "0.00"))
TAXA_ENTREGA_PEQUENA = Decimal(os.getenv("TAXA_ENTREGA_PEQUENA", "6.00"))
AREA_ENTREGA = "toda a cidade de Itapipoca"

FORMAS_PAGAMENTO = {"dinheiro": "Dinheiro", "pix": "Pix", "cartao": "Cartão (maquininha)"}
CHAVE_PIX = os.getenv("CHAVE_PIX", "")

# dia da semana (0 = segunda, 6 = domingo) -> (abre, fecha). None = fechado
PONTOS = {
    "ponto1": {
        "nome": os.getenv("PONTO1_NOME", "Loja 1"),
        "endereco": os.getenv("PONTO1_ENDERECO", "(endereço da loja 1)"),
        "horarios": {0: (7, 19), 1: (7, 19), 2: (7, 19), 3: (7, 19), 4: (7, 19), 5: (7, 19), 6: (7, 12)},
    },
    "ponto2": {
        "nome": os.getenv("PONTO2_NOME", "Loja 2"),
        "endereco": os.getenv("PONTO2_ENDERECO", "(endereço da loja 2)"),
        "horarios": {0: (8, 17), 1: (8, 17), 2: (8, 17), 3: (8, 17), 4: (8, 17), 5: (8, 13), 6: None},
    },
}
PONTO_ENTREGAS = "ponto1"  # loja que separa os pedidos de entrega

DIAS_REPOSICAO = "segunda e quinta"

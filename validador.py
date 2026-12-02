# confere a resposta da ia antes de mandar pro cliente.
# no primeiro teste ela inventou preço, número de pedido e chave pix, então aqui eu barro isso
import json
import re
from decimal import Decimal

import catalogo
import config
from carrinho import brl
from catalogo import normalizar

# pega também "R? 2,00" e "R 2,00", que a ia já escreveu errado
RE_VALOR = re.compile(r"\bR[$?]?\s?(\d{1,3}(?:\.\d{3})*,\d{2})")
RE_NUM_PEDIDO = re.compile(r"pedido\W{0,4}(?:n[ºo°.]*\s*|numero\s*|#\s*)?(\d{2,})", re.IGNORECASE)
RE_DIZ_FINALIZOU = re.compile(
    r"(finalizei|pedido (foi |esta |ja foi )?(finalizado|registrado|confirmado|feito)|numero do pedido|"
    r"ja (sai|esta saindo) para)")
# coisa com cara de chave pix: "chave pix: xxx", email, chave aleatória, cpf/cnpj/telefone
RE_PARECE_CHAVE = re.compile(
    r"chave pix[ \t]*(?:e[ \t]+)?[:=][ \t]*\S+|[\w.+-]+@[\w-]+\.\w+|\b[0-9a-f]{8}-[0-9a-f]{4}|(?:\d[ .\-/()]*){11,}")


def valores_permitidos(historico):
    permitidos = {brl(config.ENTREGA_GRATIS_A_PARTIR), brl(config.TAXA_ENTREGA), brl(config.TAXA_ENTREGA_PEQUENA)}
    for m in historico:
        # valor que o próprio cliente falou pode ser repetido ("não consigo fazer por R$ 3,00").
        # se ela colar esse valor num produto, o precos_trocados pega
        if m.get("role") in ("tool", "user"):
            permitidos.update("R$ " + v for v in RE_VALOR.findall(m.get("content") or ""))
        if m.get("role") == "user":
            permitidos.update(_valores_falados(m.get("content") or ""))
    return {p.replace("R$ ", "") for p in permitidos}


# cliente escreve "3 reais", "R$ 3", "5,50 conto"
def _valores_falados(texto):
    achados = re.findall(r"(?:R\$\s?(\d+(?:,\d{1,2})?)|(\d+(?:,\d{1,2})?)\s*(?:reais|real|conto))", texto, re.I)
    saida = set()
    for a, b in achados:
        inteiro, _, cent = (a or b).partition(",")
        saida.add(brl(Decimal(f"{inteiro}.{cent or '0'}")))
    return saida


# pra cada produto: o preço do catálogo + os valores que as ferramentas mandaram junto dele
def _valores_por_produto(historico):
    por_produto = {normalizar(p.nome): {brl(p.preco).replace("R$ ", "")} for p in catalogo.carregar()}

    def andar(obj):
        if isinstance(obj, dict):
            nome = normalizar(str(obj.get("produto", "")))
            if nome:
                por_produto.setdefault(nome, set()).update(RE_VALOR.findall(json.dumps(obj, ensure_ascii=False)))
            for v in obj.values():
                andar(v)
        elif isinstance(obj, list):
            for v in obj:
                andar(v)

    for m in historico:
        if m.get("role") == "tool":
            try:
                andar(json.loads(m.get("content") or "{}"))
            except (json.JSONDecodeError, TypeError):
                pass
    return por_produto


# valor que existe, mas no produto errado (ela já ofereceu cebola com o preço da laranja)
def precos_trocados(texto, historico):
    por_produto = _valores_por_produto(historico)
    nomes = sorted(por_produto, key=len, reverse=True)  # "cebola roxa" antes de "cebola"
    erros, inicio = [], 0
    for m in RE_VALOR.finditer(texto):
        trecho = normalizar(re.split(r"[\n•;]", texto[inicio:m.start()])[-1])
        inicio = m.end()
        achado = next((n for n in nomes if re.search(r"\b" + re.escape(n), trecho)), None)
        if achado and m.group(1) not in por_produto[achado]:
            erros.append(f"R$ {m.group(1)} não é o valor de {achado}")
    return erros


def problemas(texto, historico, pedidos_validos):
    erros = []
    permitidos = valores_permitidos(historico)
    inventados = sorted({v for v in RE_VALOR.findall(texto) if v not in permitidos})
    if inventados:
        erros.append("Você citou valores que NÃO vieram das ferramentas: "
                     + ", ".join("R$ " + v for v in inventados)
                     + ". Use buscar_produtos/ver_carrinho e cite só os valores retornados.")
    trocados = precos_trocados(texto, historico)
    if trocados:
        erros.append("Preço trocado: " + "; ".join(trocados)
                     + ". Cite o preço de cada produto exatamente como a ferramenta retornou para ELE.")

    normal = normalizar(texto)
    numeros = set(RE_NUM_PEDIDO.findall(normal))
    if numeros - pedidos_validos:
        erros.append("Você citou um número de pedido que não existe. Só a ferramenta finalizar_pedido gera número.")
    if RE_DIZ_FINALIZOU.search(normal) and not pedidos_validos:
        erros.append("Você disse que o pedido foi finalizado, mas finalizar_pedido não foi executado com sucesso. "
                     "Se o cliente ainda não confirmou o resumo, mostre o resumo e PARE, esperando a resposta dele.")
    # falar "a loja manda a chave pix" pode, o que não pode é mandar uma chave que não é a da loja
    sem_chave_real = normal.replace(normalizar(config.CHAVE_PIX), " ") if config.CHAVE_PIX else normal
    if "pix" in normal and RE_PARECE_CHAVE.search(sem_chave_real):
        erros.append("Não invente chave Pix. Só envie a chave retornada por finalizar_pedido; "
                     "se não veio chave, diga que a loja envia a chave em seguida.")
    return erros


# whatsapp não entende markdown: **negrito** vira *negrito*, tabela vira lista, tira os #
def formatar_whatsapp(texto):
    linhas = []
    texto = RE_VALOR.sub(lambda m: "R$ " + m.group(1), texto)
    for linha in texto.replace("**", "*").splitlines():
        crua = linha.strip()
        if re.fullmatch(r"\|?[\s:\-|]+\|?", crua) and "-" in crua:
            continue  # linha |---|---| da tabela
        if crua.startswith("|") and crua.endswith("|"):
            celulas = [c.strip() for c in crua.strip("|").split("|") if c.strip() and c.strip() not in ("–", "-")]
            linha = "• " + " · ".join(celulas)
        linha = re.sub(r"^#{1,6}\s*", "", linha)
        linhas.append(linha)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(linhas)).strip()

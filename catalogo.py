# produtos e preços. vem da planilha do google publicada como csv (PLANILHA_URL),
# assim o dono muda os preços pelo celular. sem planilha, usa o produtos.csv
import csv
import difflib
import io
import logging
import os
import time
import unicodedata
import urllib.request
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

log = logging.getLogger(__name__)

PLANILHA_URL = os.getenv("PLANILHA_URL", "")
ARQUIVO_LOCAL = Path(__file__).with_name("produtos.csv")
CACHE_SEG = 300


@dataclass
class Produto:
    nome: str
    categoria: str
    unidade: str
    preco: Decimal
    disponivel: bool

    @property
    def fracionado(self):
        return normalizar(self.unidade) == "kg"


def normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto.lower().strip())
    return "".join(c for c in texto if not unicodedata.combining(c))


# "bananas maduras" -> ["banana", "madura"]
def tokens(texto):
    saida = []
    for t in normalizar(texto).replace(",", " ").replace("-", " ").split():
        if len(t) > 3 and t.endswith("s"):
            t = t[:-1]
        saida.append(t)
    return saida


def _preco(valor):
    v = valor.replace("R$", "").replace(" ", "").strip()
    if "," in v:
        v = v.replace(".", "").replace(",", ".")
    return Decimal(v)


def ler_csv(texto):
    primeira = texto.splitlines()[0] if texto.strip() else ""
    delimitador = ";" if primeira.count(";") > primeira.count(",") else ","
    produtos = []
    for i, linha in enumerate(csv.DictReader(io.StringIO(texto), delimiter=delimitador), start=2):
        linha = {normalizar(k or ""): (v or "").strip() for k, v in linha.items()}
        if not linha.get("produto"):
            continue
        try:
            produtos.append(Produto(
                nome=linha["produto"],
                categoria=linha.get("categoria") or "Outros",
                unidade=(linha.get("unidade") or "un").strip().lower(),
                preco=_preco(linha.get("preco", "")),
                disponivel=normalizar(linha.get("disponivel", "sim")) not in ("nao", "n", "0", "false", "esgotado"),
            ))
        except (InvalidOperation, KeyError):
            log.warning("Linha %s da planilha ignorada (preço inválido): %s", i, linha)
    return produtos


_cache = {"produtos": [], "quando": 0.0}


def carregar(forcar=False):
    if not forcar and _cache["produtos"] and time.time() - _cache["quando"] < CACHE_SEG:
        return _cache["produtos"]
    try:
        if PLANILHA_URL:
            with urllib.request.urlopen(PLANILHA_URL, timeout=10) as r:
                texto = r.read().decode("utf-8-sig")
        else:
            texto = ARQUIVO_LOCAL.read_text(encoding="utf-8-sig")
        produtos = ler_csv(texto)
        if produtos:
            _cache.update(produtos=produtos, quando=time.time())
    except Exception:
        # se a planilha cair, continua com a última versão que deu certo
        log.exception("Falha ao carregar o catálogo")
    return _cache["produtos"]


# usado nos testes
def definir_catalogo(produtos):
    _cache.update(produtos=produtos, quando=time.time() + 10**9)


# aceita sem acento, plural e erro de digitação
def buscar(termo, limite=5):
    produtos = carregar()
    alvo = tokens(termo)
    if not alvo:
        return []
    alvo_txt = " ".join(alvo)
    pontuados = []
    for p in produtos:
        nome = tokens(p.nome)
        nome_txt = " ".join(nome)
        if nome_txt == alvo_txt:
            nota = 100
        elif all(any(a == n or n.startswith(a) for n in nome) for a in alvo):
            exatos = sum(1 for a in alvo if a in nome)
            nota = 80 + 10 * exatos / len(alvo) - (len(nome) - len(alvo))  # prefere palavra exata e nome curto
        else:
            nota = difflib.SequenceMatcher(None, alvo_txt, nome_txt).ratio() * 70
        if nota >= 50:
            pontuados.append((nota, p))
    pontuados.sort(key=lambda x: -x[0])
    if pontuados and pontuados[0][0] == 100:
        return [pontuados[0][1]]
    return [p for _, p in pontuados[:limite]]


def categorias():
    return sorted({p.categoria for p in carregar() if p.disponivel})


def da_categoria(categoria):
    c = normalizar(categoria)
    return [p for p in carregar() if p.disponivel and normalizar(p.categoria).startswith(c[:5])]

# servidor do webhook: uvicorn app:app --host 0.0.0.0 --port 8000
import asyncio
import hmac
import html
import logging
import os
import time
from collections import OrderedDict, defaultdict
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # tem que vir antes dos outros imports, eles leem o .env

from fastapi import BackgroundTasks, FastAPI, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse

import admin
import agente
import banco
import catalogo
import horarios
import whatsapp as wa
from carrinho import brl
from ferramentas import Sessao

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("app")

VERIFY_TOKEN = os.getenv("WEBHOOK_VERIFY_TOKEN", "")
APP_SECRET = os.getenv("META_APP_SECRET", "")
ADMINS = [n.strip() for n in os.getenv("ADMIN_NUMEROS", "").split(",") if n.strip()]
SENHA_PAINEL = os.getenv("SENHA_PAINEL", "")
EXPIRA_SESSAO = 3 * 60 * 60

app = FastAPI(title="JVS Bot")
con = banco.conectar()
catalogo.carregar()
sessoes: dict[str, Sessao] = {}
travas = defaultdict(asyncio.Lock)  # uma por cliente, pra duas mensagens seguidas não bagunçarem o carrinho
ja_processadas = OrderedDict()      # a meta às vezes manda o mesmo webhook duas vezes

if not APP_SECRET:
    log.warning("META_APP_SECRET vazio: o webhook vai recusar tudo até preencher no .env")


def senha_ok(senha):
    return bool(SENHA_PAINEL) and hmac.compare_digest(str(senha or ""), SENHA_PAINEL)


def eh_admin(numero):
    return any(wa.mesmo_numero(numero, a) for a in ADMINS)


def obter_sessao(cliente, nome):
    s = sessoes.get(cliente)
    if s is None or time.time() - s.ultimo_uso > EXPIRA_SESSAO:
        s = sessoes[cliente] = Sessao(cliente=cliente)
    s.nome_perfil = nome or s.nome_perfil
    s.ultimo_uso = time.time()
    return s


async def avisar_donos(texto, enviar):
    for numero in ADMINS:
        if not await enviar(numero, texto):
            # geralmente é a janela de 24h fechada; o pedido continua no /painel
            log.warning("Aviso não entregue ao dono %s", wa.mascarar(numero))


# enviar = função que manda a mensagem. no whatsapp é a da meta, na página /teste só guarda pra mostrar
async def processar(m, enviar=None):
    teste = enviar is not None
    enviar = enviar or wa.enviar_texto
    if m["id"] in ja_processadas:
        return
    ja_processadas[m["id"]] = None
    if len(ja_processadas) > 2000:
        ja_processadas.popitem(last=False)

    de = m["de"]
    if not teste:
        try:
            await wa.marcar_lida(m["id"])
        except Exception:
            pass

    texto = (m["texto"] or "").strip()
    if texto.lower() == "#meuid":
        await enviar(de, f"Seu identificador no WhatsApp é: {de}")
        return
    if eh_admin(de) and texto.startswith("#"):
        for destino, msg in admin.processar(texto, con, sessoes):
            await enviar(destino or de, msg)
        return

    async with travas[de]:
        s = obter_sessao(de, m["nome"])

        if m["tipo"] == "audio" and m["audio_id"]:
            try:
                texto = await agente.transcrever(await wa.baixar_midia(m["audio_id"])) or ""
                if texto:
                    banco.registrar_evento(con, de, "audio_transcrito")
            except Exception:
                log.exception("Falha ao transcrever áudio")
            if not texto:
                await enviar(de, "Não consegui ouvir seu áudio 😕 Pode escrever, por favor?")
                return
        elif not texto:
            await enviar(de, "Por enquanto eu entendo só mensagens de texto e áudio 🙂")
            return

        banco.registrar_evento(con, de, "mensagem_cliente", formato=m["tipo"])

        if s.transferida:
            await avisar_donos(f"💬 {s.nome_perfil or de} (wa.me/{de}): {texto}\n\nResponda: #r {de} mensagem", enviar)
            return

        try:
            resposta = await agente.responder(s, texto, con)
        except Exception:
            log.exception("Falha no agente para %s", wa.mascarar(de))
            banco.registrar_evento(con, de, "erro", motivo="exceção")
            resposta = "Estou com instabilidade agora 😕 Tente de novo em instantes ou digite *atendente*."

        if await enviar(de, resposta):
            banco.registrar_evento(con, de, "resposta_enviada")

        avisos, s.avisos_dono = s.avisos_dono, []
        for aviso in avisos:
            await avisar_donos(aviso, enviar)


@app.get("/")
def raiz():
    return {"status": "ok", "produtos": len(catalogo.carregar())}


@app.get("/webhook")
def verificar(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and VERIFY_TOKEN and p.get("hub.verify_token") == VERIFY_TOKEN:
        return PlainTextResponse(p.get("hub.challenge", ""))
    return Response(status_code=403)


@app.post("/webhook")
async def receber(request: Request, tarefas: BackgroundTasks):
    corpo = await request.body()
    if not wa.assinatura_valida(corpo, request.headers.get("X-Hub-Signature-256"), APP_SECRET):
        log.warning("Webhook com assinatura inválida recusado")
        return Response(status_code=403)
    payload = await request.json()
    for f in wa.extrair_falhas(payload):
        log.warning("Mensagem não entregue para %s: erro %s (%s)", wa.mascarar(f["para"]), f["codigo"], f["motivo"])
        banco.registrar_evento(con, f["para"], "erro", motivo="entrega", codigo=f["codigo"])
    for m in wa.extrair_mensagens(payload):
        tarefas.add_task(processar, m)
    return {"ok": True}  # responde logo pra meta não reenviar, o resto roda em segundo plano


@app.get("/painel", response_class=HTMLResponse)
def painel(senha: str = ""):
    if not senha_ok(senha):
        return HTMLResponse("Acesso negado", status_code=403)
    m = banco.metricas(con, horarios.agora().date().isoformat())
    linhas = "".join(
        f"<tr><td>#{p['id']}</td><td>{p['criado_em'][11:16]}</td><td>{html.escape(p['nome'] or '')}</td>"
        f"<td>{p['tipo']}</td><td>{html.escape(p['endereco'] or p['ponto'] or '')}</td>"
        f"<td>{p['pagamento']}</td><td>{brl(Decimal(p['total']))}</td><td>{p['status']}</td>"
        f"<td><pre>{html.escape(p['itens'] or '')}</pre></td></tr>"
        for p in banco.pedidos_do_dia(con))
    return f"""<!doctype html><html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="refresh" content="60">
<title>JVS - Pedidos</title><style>
body{{font-family:system-ui,sans-serif;margin:16px;background:#f6f8f4;color:#1d2a1d}}
h1{{color:#2e7d32}} .cards{{display:flex;gap:12px;flex-wrap:wrap}}
.card{{background:#fff;border-radius:10px;padding:12px 16px;box-shadow:0 1px 3px #0002}}
.card b{{display:block;font-size:22px}} table{{border-collapse:collapse;width:100%;background:#fff;margin-top:16px}}
td,th{{border-bottom:1px solid #ddd;padding:8px;text-align:left;vertical-align:top}} pre{{margin:0;font-family:inherit}}
</style></head><body><h1>JVS Frutas e Verduras: pedidos de hoje</h1>
<div class="cards">
<div class="card">Pedidos<b>{m['pedidos']}</b></div>
<div class="card">Vendas<b>{brl(Decimal(str(m['vendas'])))}</b></div>
<div class="card">Clientes<b>{m['clientes']}</b></div>
<div class="card">Transferências<b>{m['transferencias']}</b></div>
<div class="card">Respostas enviadas<b>{m['respostas_enviadas']}</b></div>
<div class="card">Custo IA<b>US$ {m['custo_ia_usd']}</b></div>
</div>
<table><tr><th>Nº</th><th>Hora</th><th>Cliente</th><th>Tipo</th><th>Endereço/Loja</th><th>Pagamento</th>
<th>Total</th><th>Status</th><th>Itens</th></tr>{linhas or '<tr><td colspan="9">Nenhum pedido hoje.</td></tr>'}</table>
<p style="color:#666">Atualiza sozinho a cada minuto.</p></body></html>"""


# página pra testar o bot sem a meta: cliente de um lado, whatsapp do dono do outro
CLIENTE_TESTE = "5500000000000"


@app.get("/teste", response_class=HTMLResponse)
def pagina_teste():
    return FileResponse(Path(__file__).with_name("teste.html"))


@app.post("/teste/enviar")
async def teste_enviar(request: Request):
    dados = await request.json()
    if not senha_ok(dados.get("senha")):
        return Response(status_code=403)
    if dados.get("quem") == "dono" and not ADMINS:
        return {"mensagens": [{"para": "dono", "texto": "Coloque seu número em ADMIN_NUMEROS no .env."}]}
    saida = []

    async def guardar(para, texto):
        saida.append({"para": "cliente" if para == CLIENTE_TESTE else "dono", "texto": texto})
        return True

    de = ADMINS[0] if dados.get("quem") == "dono" else CLIENTE_TESTE
    await processar({"id": f"teste-{time.time()}", "de": de, "nome": "Cliente teste", "tipo": "text",
                     "texto": str(dados.get("texto", ""))[:1000], "audio_id": None}, guardar)
    return {"mensagens": saida}

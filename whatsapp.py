# envio e recebimento pela cloud api da meta
import hashlib
import hmac
import logging
import os

import httpx

log = logging.getLogger(__name__)

VERSAO = os.getenv("GRAPH_API_VERSION", "v26.0")
TOKEN = os.getenv("WHATSAPP_TOKEN", "")
PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
BASE = f"https://graph.facebook.com/{VERSAO}"
LIMITE_TEXTO = 4000


# lgpd: não deixo número completo no log
def mascarar(numero):
    return numero[:4] + "*****" + numero[-4:] if len(numero) > 8 else "***"


# o whatsapp às vezes manda o celular sem o 9 (5588999991234 e 558899991234 são a mesma pessoa)
def variantes_numero(numero):
    n = "".join(c for c in numero if c.isdigit())
    v = {n}
    if n.startswith("55") and len(n) == 13 and n[4] == "9":
        v.add(n[:4] + n[5:])
    if n.startswith("55") and len(n) == 12:
        v.add(n[:4] + "9" + n[4:])
    return v


def mesmo_numero(a, b):
    return bool(variantes_numero(a) & variantes_numero(b))


# confere se o webhook veio mesmo da meta. sem a chave secreta recusa tudo, senão qualquer um
# podia mandar um post fingindo ser o dono e usar os comandos #
def assinatura_valida(corpo, cabecalho, app_secret):
    if not app_secret or not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(app_secret.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecalho[7:])


def extrair_mensagens(payload):
    saida = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            valor = change.get("value", {})
            nomes = {c.get("wa_id"): c.get("profile", {}).get("name", "") for c in valor.get("contacts", [])}
            for m in valor.get("messages", []):
                tipo = m.get("type")
                saida.append({
                    "id": m.get("id"), "de": m.get("from"), "nome": nomes.get(m.get("from"), ""), "tipo": tipo,
                    "texto": m.get("text", {}).get("body", "") if tipo == "text" else None,
                    "audio_id": m.get("audio", {}).get("id") if tipo == "audio" else None,
                })
    return saida


# a meta avisa pelo webhook quando uma mensagem não foi entregue; sem isso o erro some
def extrair_falhas(payload):
    falhas = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for st in change.get("value", {}).get("statuses", []):
                if st.get("status") == "failed":
                    erro = (st.get("errors") or [{}])[0]
                    falhas.append({"para": st.get("recipient_id", ""), "codigo": erro.get("code"),
                                   "motivo": erro.get("title") or erro.get("message", "")})
    return falhas


def _cabecalhos():
    return {"Authorization": f"Bearer {TOKEN}"}


async def enviar_texto(para, texto):
    partes = [texto[i:i + LIMITE_TEXTO] for i in range(0, len(texto), LIMITE_TEXTO)] or [""]
    ok = True
    async with httpx.AsyncClient(timeout=20) as cli:
        for parte in partes:
            r = await cli.post(f"{BASE}/{PHONE_NUMBER_ID}/messages", headers=_cabecalhos(), json={
                "messaging_product": "whatsapp", "recipient_type": "individual",
                "to": para, "type": "text", "text": {"preview_url": False, "body": parte}})
            if r.status_code >= 400:
                ok = False
                log.error("Falha ao enviar para %s: %s %s", mascarar(para), r.status_code, r.text[:300])
    return ok


async def marcar_lida(message_id):
    async with httpx.AsyncClient(timeout=10) as cli:
        await cli.post(f"{BASE}/{PHONE_NUMBER_ID}/messages", headers=_cabecalhos(), json={
            "messaging_product": "whatsapp", "status": "read", "message_id": message_id})


async def baixar_midia(media_id):
    async with httpx.AsyncClient(timeout=30) as cli:
        info = await cli.get(f"{BASE}/{media_id}", headers=_cabecalhos())
        info.raise_for_status()
        arquivo = await cli.get(info.json()["url"], headers=_cabecalhos())
        arquivo.raise_for_status()
        return arquivo.content

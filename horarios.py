# quem decide se a loja tá aberta é o código, a ia não sabe que horas são
from datetime import datetime
from zoneinfo import ZoneInfo

import config

DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def agora():
    return datetime.now(ZoneInfo(config.FUSO))


def aberto(ponto_id, momento):
    h = config.PONTOS[ponto_id]["horarios"].get(momento.weekday())
    if not h:
        return False
    hora = momento.hour + momento.minute / 60
    return h[0] <= hora < h[1]


# ex.: "hoje às 7h", "amanhã às 8h", "segunda às 8h"
def proxima_abertura(ponto_id, momento):
    horarios = config.PONTOS[ponto_id]["horarios"]
    for adiante in range(8):
        dia = (momento.weekday() + adiante) % 7
        h = horarios.get(dia)
        if not h:
            continue
        if adiante == 0 and momento.hour + momento.minute / 60 >= h[0]:
            continue
        quando = "hoje" if adiante == 0 else "amanhã" if adiante == 1 else DIAS[dia]
        return f"{quando} às {h[0]}h"
    return "em breve"


# junta os dias com o mesmo horário: "segunda a sábado: 7h às 19h; domingo: 7h às 12h"
def descricao_horarios(ponto_id):
    horarios = config.PONTOS[ponto_id]["horarios"]
    grupos = []
    for dia in range(7):
        h = horarios.get(dia)
        if grupos and grupos[-1][2] == h:
            grupos[-1][1] = dia
        else:
            grupos.append([dia, dia, h])
    partes = []
    for ini, fim, h in grupos:
        dias = DIAS[ini] if ini == fim else f"{DIAS[ini]} a {DIAS[fim]}"
        partes.append(f"{dias}: {'fechado' if not h else f'{h[0]}h às {h[1]}h'}")
    return "; ".join(partes)


def resumo_status(momento):
    linhas = []
    for pid, p in config.PONTOS.items():
        if aberto(pid, momento):
            status = "ABERTA agora"
        else:
            status = f"FECHADA agora (abre {proxima_abertura(pid, momento)})"
        linhas.append(f"- {p['nome']}, {p['endereco']}: {status}. Horários: {descricao_horarios(pid)}")
    return "\n".join(linhas)

# pra conversar com o bot no terminal, sem precisar do whatsapp
import asyncio

from dotenv import load_dotenv

load_dotenv()

import agente
import banco
from ferramentas import Sessao


async def main():
    con = banco.conectar("teste_terminal.db")
    s = Sessao(cliente="5588900000000", nome_perfil="Teste")
    print("Converse com o bot (digite 'sair' para terminar)\n")
    while True:
        texto = input("Você: ").strip()
        if texto.lower() in ("sair", "exit"):
            break
        if not texto:
            continue
        resposta = await agente.responder(s, texto, con)
        print(f"\nBot: {resposta}\n")
        for aviso in s.avisos_dono:
            print(f"--- [aviso que iria para o dono] ---\n{aviso}\n-----------------------------------\n")
        s.avisos_dono.clear()


if __name__ == "__main__":
    asyncio.run(main())

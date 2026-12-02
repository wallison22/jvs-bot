# testes da lógica da loja, rodam sem internet e sem chave da api
# python -m unittest discover tests
import hashlib
import hmac
import sys
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import admin
import banco
import catalogo
import horarios
import validador
import whatsapp as wa
from carrinho import Carrinho
from ferramentas import Sessao, executar, mensagem_carrinho, mensagem_pedido, recusa_item

TZ = ZoneInfo("America/Fortaleza")
SEXTA_10H = datetime(2026, 11, 13, 10, 0, tzinfo=TZ)
DOMINGO_13H = datetime(2026, 11, 15, 13, 0, tzinfo=TZ)

CSV = """produto,categoria,unidade,preco,disponivel
Banana prata,Frutas,kg,"5,99",sim
Banana nanica,Frutas,kg,"4,99",sim
Tomate,Legumes,kg,"6,99",sim
Alface crespa,Verduras,un,"2,50",sim
Caju,Frutas,bandeja,"7,00",não
Coentro,Verduras,maço,"2,00",sim
"""


def confirmar(s, con, tipo, momento=SEXTA_10H):
    # simula o bot mostrando o resumo e o cliente respondendo "sim" na mensagem seguinte
    s.turno += 1
    executar("ver_carrinho", {"tipo_entrega": tipo}, s, con, momento)
    s.turno += 1


def setUpModule():
    catalogo.definir_catalogo(catalogo.ler_csv(CSV))


class TestCatalogo(unittest.TestCase):
    def test_le_planilha_do_google(self):
        p = catalogo.buscar("tomate")[0]
        self.assertEqual(p.preco, Decimal("6.99"))
        self.assertTrue(p.fracionado)

    def test_busca_sem_acento_e_plural(self):
        self.assertEqual(catalogo.buscar("tomates")[0].nome, "Tomate")
        self.assertEqual(len(catalogo.buscar("bananas")), 2)

    def test_indisponivel(self):
        self.assertFalse(catalogo.buscar("caju")[0].disponivel)


class TestCarrinho(unittest.TestCase):
    def test_totais(self):
        c = Carrinho()
        self.assertIsNone(c.adicionar(catalogo.buscar("tomate")[0], 1.5))
        self.assertIsNone(c.adicionar(catalogo.buscar("alface")[0], 2))
        self.assertEqual(c.subtotal, Decimal("15.49"))  # 10,49 + 5,00

    def test_unidade_inteira(self):
        c = Carrinho()
        self.assertIsNotNone(c.adicionar(catalogo.buscar("alface")[0], 1.5))

    def test_nao_adiciona_indisponivel(self):
        self.assertIsNotNone(Carrinho().adicionar(catalogo.buscar("caju")[0], 1))

    def test_resumo_ja_diz_quanto_falta(self):
        # a ia fazia a conta do "faltam R$ 0,03" de cabeça
        c = Carrinho()
        c.adicionar(catalogo.buscar("coentro")[0], 1)
        self.assertIn("Faltam R$ 18,00", c.resumo()["aviso_entrega"])
        self.assertIn("R$ 6,00", c.resumo()["aviso_entrega"])
        self.assertNotIn("aviso_entrega", c.resumo(entrega=False))  # retirada não tem aviso

    def test_taxa_de_entrega(self):
        c = Carrinho()
        c.adicionar(catalogo.buscar("coentro")[0], 1)                 # R$ 2,00
        self.assertEqual(c.taxa(entrega=True), Decimal("6.00"))        # abaixo de R$ 20: paga R$ 6
        self.assertEqual(c.taxa(entrega=False), Decimal("0.00"))       # retirada: grátis
        c.adicionar(catalogo.buscar("tomate")[0], 3)                  # + R$ 20,97
        self.assertEqual(c.taxa(entrega=True), Decimal("0.00"))        # a partir de R$ 20: grátis
        self.assertIsNone(c.aviso_entrega())


class TestHorarios(unittest.TestCase):
    def test_sexta_manha(self):
        self.assertTrue(horarios.aberto("ponto1", SEXTA_10H))
        self.assertTrue(horarios.aberto("ponto2", SEXTA_10H))

    def test_domingo_tarde(self):
        self.assertFalse(horarios.aberto("ponto1", DOMINGO_13H))
        self.assertEqual(horarios.proxima_abertura("ponto1", DOMINGO_13H), "amanhã às 7h")
        self.assertEqual(horarios.proxima_abertura("ponto2", DOMINGO_13H), "amanhã às 8h")

    def test_descricao(self):
        self.assertEqual(horarios.descricao_horarios("ponto1"),
                         "segunda a sábado: 7h às 19h; domingo: 7h às 12h")


class TestPedido(unittest.TestCase):
    def setUp(self):
        self.con = banco.conectar(":memory:")
        self.s = Sessao(cliente="5588999991234", nome_perfil="Maria")

    def test_valor_em_reais(self):
        # "me vê 5 reais de tomate": quem calcula o peso é o código (ela já fez 3 ÷ 7,49 de cabeça)
        r = executar("adicionar_item", {"produto": "tomate", "valor_reais": 5}, self.s, self.con, SEXTA_10H)
        self.assertEqual(r["quantidade_calculada"], "0,71 kg")
        self.assertEqual(r["carrinho"]["subtotal"], "R$ 4,96")
        r = executar("adicionar_item", {"produto": "alface crespa", "valor_reais": 5}, self.s, self.con, SEXTA_10H)
        self.assertIn("unidades", r["erro"])

    def test_ambiguo_pergunta(self):
        r = executar("adicionar_item", {"produto": "banana", "quantidade": 1}, self.s, self.con, SEXTA_10H)
        self.assertTrue(r.get("ambiguo"))

    def test_pedido_completo_entrega(self):
        executar("adicionar_item", {"produto": "Banana prata", "quantidade": 2}, self.s, self.con, SEXTA_10H)
        executar("adicionar_item", {"produto": "tomate", "quantidade": 2}, self.s, self.con, SEXTA_10H)
        confirmar(self.s, self.con, "entrega")
        r = executar("finalizar_pedido", {"nome": "Maria", "tipo_entrega": "entrega",
                                          "endereco": "Rua A, 123, Centro, perto da praça",
                                          "pagamento": "dinheiro", "troco_para": 50},
                     self.s, self.con, SEXTA_10H)
        self.assertTrue(r["ok"])
        self.assertEqual(r["total"], "R$ 25,96")
        self.assertIn("NOVO PEDIDO #1", self.s.avisos_dono[0])
        self.assertIn("troco para R$ 50,00", self.s.avisos_dono[0])
        self.assertFalse(self.s.carrinho.itens)  # carrinho esvaziado

    def test_entrega_pequena_paga_taxa(self):
        # abaixo de R$ 20 não bloqueia, só cobra os R$ 6
        executar("adicionar_item", {"produto": "coentro", "quantidade": 1}, self.s, self.con, SEXTA_10H)
        confirmar(self.s, self.con, "entrega")
        r = executar("finalizar_pedido", {"nome": "Maria", "tipo_entrega": "entrega",
                                          "endereco": "Rua A, 123, Centro", "pagamento": "pix"},
                     self.s, self.con, SEXTA_10H)
        self.assertTrue(r["ok"])
        self.assertEqual(r["total"], "R$ 8,00")
        self.assertIn("Taxa de entrega: R$ 6,00", self.s.avisos_dono[0])

    def test_retirada_pequena_pode(self):
        executar("adicionar_item", {"produto": "coentro", "quantidade": 1}, self.s, self.con, DOMINGO_13H)
        confirmar(self.s, self.con, "retirada", DOMINGO_13H)
        r = executar("finalizar_pedido", {"nome": "Maria", "tipo_entrega": "retirada",
                                          "ponto_retirada": "ponto2", "pagamento": "pix"},
                     self.s, self.con, DOMINGO_13H)
        self.assertTrue(r["ok"])
        self.assertIn("abre amanhã às 8h", r["prazo"])

    def test_exige_endereco(self):
        executar("adicionar_item", {"produto": "tomate", "quantidade": 3}, self.s, self.con, SEXTA_10H)
        r = executar("finalizar_pedido", {"nome": "Maria", "tipo_entrega": "entrega", "pagamento": "pix"},
                     self.s, self.con, SEXTA_10H)
        self.assertIn("endereço", r["erro"])


class TestConfirmacao(unittest.TestCase):
    def setUp(self):
        self.con = banco.conectar(":memory:")
        self.s = Sessao(cliente="5588999991234")
        executar("adicionar_item", {"produto": "tomate", "quantidade": 3}, self.s, self.con, SEXTA_10H)
        self.args = {"nome": "Ana", "tipo_entrega": "retirada", "ponto_retirada": "ponto1", "pagamento": "pix"}

    def test_nao_finaliza_sem_resumo(self):
        self.s.turno = 1
        self.assertIn("Ainda não pode", executar("finalizar_pedido", self.args, self.s, self.con, SEXTA_10H)["erro"])

    def test_nao_finaliza_na_mesma_mensagem_do_resumo(self):
        self.s.turno = 1
        executar("ver_carrinho", {"tipo_entrega": "retirada"}, self.s, self.con, SEXTA_10H)
        self.assertIn("erro", executar("finalizar_pedido", self.args, self.s, self.con, SEXTA_10H))

    def test_carrinho_mudou_depois_do_resumo(self):
        confirmar(self.s, self.con, "retirada")
        executar("adicionar_item", {"produto": "coentro", "quantidade": 1}, self.s, self.con, SEXTA_10H)
        self.assertIn("erro", executar("finalizar_pedido", self.args, self.s, self.con, SEXTA_10H))

    def test_mostrar_resumo_de_novo_nao_trava(self):
        # no "pode fechar" a ia mostrava o resumo de novo e o pedido nunca fechava
        self.s.turno = 1
        executar("ver_carrinho", {"tipo_entrega": "retirada"}, self.s, self.con, SEXTA_10H)
        self.s.turno = 2
        executar("ver_carrinho", {"tipo_entrega": "retirada"}, self.s, self.con, SEXTA_10H)
        self.assertTrue(executar("finalizar_pedido", self.args, self.s, self.con, SEXTA_10H).get("ok"))


class TestItemNaoPedido(unittest.TestCase):
    def setUp(self):
        self.s = Sessao(cliente="5588999991234")
        self.s.historico = [{"role": "user", "content": "quero 2 kg de tomates e 1 kg de banana prata"}]

    def test_produto_que_o_cliente_pediu(self):
        self.assertIsNone(recusa_item(self.s, "tomate"))
        self.assertIsNone(recusa_item(self.s, "Banana prata"))

    def test_barra_produto_inventado(self):
        # a ia colocou cebola sozinha pra chegar nos R$ 20
        self.assertIn("não pediu", recusa_item(self.s, "coentro"))

    def test_aceita_sugestao_que_o_cliente_aceitou(self):
        self.s.historico += [{"role": "assistant", "content": "Faltam R$ 0,03 pro mínimo. Quer um coentro?"},
                             {"role": "user", "content": "pode ser"}]
        self.assertIsNone(recusa_item(self.s, "coentro"))

    def test_banana_sem_dizer_qual(self):
        # "tem banana? quero 2 kg" e ela escolheu a prata sozinha
        self.s.historico = [{"role": "user", "content": "tem banana? quero 2 kg"}]
        self.assertIn("qual opção", recusa_item(self.s, "Banana prata"))
        self.s.historico.append({"role": "user", "content": "a prata"})
        self.assertIsNone(recusa_item(self.s, "Banana prata"))

    def test_nao_tira_item_sem_o_cliente_pedir(self):
        # "não quero mais nada não, pode mandar com a taxa" e ela tirou o coentro
        self.s.historico.append({"role": "user", "content": "não quero mais nada não, pode mandar com a taxa mesmo"})
        self.assertIn("tirar", recusa_item(self.s, "tomate", remover=True))
        self.s.historico.append({"role": "user", "content": "tira o tomate"})
        self.assertIsNone(recusa_item(self.s, "tomate", remover=True))

    def test_resumo_de_entrega_pede_sugestao(self):
        con = banco.conectar(":memory:")
        s = Sessao(cliente="5588999991234")
        s.carrinho.adicionar(catalogo.buscar("coentro")[0], 1)
        self.assertIn("sugira", executar("ver_carrinho", {"tipo_entrega": "entrega"}, s, con, SEXTA_10H)["o_que_fazer"])
        self.assertNotIn("o_que_fazer", executar("ver_carrinho", {"tipo_entrega": "retirada"}, s, con, SEXTA_10H))


class TestRespostaReserva(unittest.TestCase):
    def test_carrinho_abaixo_do_minimo(self):
        s = Sessao(cliente="5588999991234")
        s.carrinho.adicionar(catalogo.buscar("coentro")[0], 1)
        msg = mensagem_carrinho(s)
        self.assertIn("Faltam R$ 18,00", msg)
        self.assertIn("Retirada na loja é grátis", msg)

    def test_lembra_pedido_de_mensagem_anterior(self):
        con = banco.conectar(":memory:")
        s = Sessao(cliente="5588999991234", nome_perfil="Maria")
        executar("adicionar_item", {"produto": "tomate", "quantidade": 3}, s, con, SEXTA_10H)
        confirmar(s, con, "retirada")
        executar("finalizar_pedido", {"tipo_entrega": "retirada", "ponto_retirada": "ponto1", "pagamento": "pix"},
                 s, con, SEXTA_10H)
        self.assertEqual(s.pedidos, {"1"})


class TestMensagemPedido(unittest.TestCase):
    def test_mensagem_feita_pelo_codigo(self):
        r = {"ok": True, "numero_pedido": 7, "total": "R$ 20,47", "prazo": "Vamos separar e sair para entrega.",
             "pagamento": "Pix"}
        msg = mensagem_pedido(r)
        self.assertIn("#7", msg)
        self.assertIn("R$ 20,47", msg)
        self.assertIn("chave Pix em seguida", msg)
        self.assertEqual(validador.problemas(msg, [{"role": "tool", "content": str(r)}], {"7"}), [])


class TestValidador(unittest.TestCase):
    HIST = [{"role": "tool", "content": '{"preco": "R$ 5,99/kg", "total": "R$ 11,98"}'}]

    def test_aceita_valor_da_ferramenta(self):
        self.assertEqual(validador.problemas("Fica R$ 11,98.", self.HIST, set()), [])

    def test_barra_preco_de_outro_produto(self):
        # ela ofereceu cebola com o preço de outro produto da busca
        hist = [{"role": "tool", "content": '{"produtos": [{"produto": "Tomate", "preco": "R$ 6,99/kg"}, '
                                            '{"produto": "Coentro", "preco": "R$ 2,00/maço"}]}'}]
        self.assertTrue(validador.problemas("Posso pôr 1 maço de coentro por R$ 6,99", hist, set()))
        self.assertEqual(validador.problemas("Tomate R$ 6,99/kg e coentro R$ 2,00", hist, set()), [])

    def test_aceita_total_do_item(self):
        hist = [{"role": "tool", "content": '{"itens": [{"produto": "Tomate", "quantidade": "2 kg", '
                                            '"total": "R$ 13,98"}], "subtotal": "R$ 13,98"}'}]
        self.assertEqual(validador.problemas("• Tomate – 2 kg – R$ 13,98\nSubtotal: R$ 13,98", hist, set()), [])

    def test_valor_com_erro_de_digitacao_tambem_e_conferido(self):
        # a ia escreveu "R? 2,00" uma vez
        self.assertTrue(validador.problemas("Coentro R? 9,99", self.HIST, set()))
        self.assertEqual(validador.formatar_whatsapp("Banana R? 5,99/kg"), "Banana R$ 5,99/kg")

    def test_barra_preco_inventado(self):
        self.assertTrue(validador.problemas("Maçã a R$ 8,99/kg", self.HIST, set()))

    def test_pode_repetir_valor_que_o_cliente_falou(self):
        # "faz por 3 reais" e o "não consigo por R$ 3,00" era barrado
        hist = self.HIST + [{"role": "user", "content": "faz o abacate por 3 reais pra mim"}]
        self.assertEqual(validador.problemas("Não consigo fazer por R$ 3,00, desculpa!", hist, set()), [])
        hist = [{"role": "tool", "content": '{"produtos": [{"produto": "Tomate", "preco": "R$ 6,99/kg"}]}'},
                {"role": "user", "content": "o tomate não é R$ 3,00?"}]
        self.assertTrue(validador.problemas("Sim, o tomate está R$ 3,00", hist, set()))  # mas não vira preço

    def test_barra_pedido_inventado(self):
        erros = validador.problemas("Perfeito, já finalizei seu pedido! Número do pedido: 8427", self.HIST, set())
        self.assertEqual(len(erros), 2)

    def test_aceita_pedido_real(self):
        self.assertEqual(validador.problemas("Seu pedido #12 foi registrado!", self.HIST, {"12"}), [])

    def test_barra_chave_pix_inventada(self):
        self.assertTrue(validador.problemas("Chave Pix: 84b3f7a1-9c2d", self.HIST, set()))
        self.assertTrue(validador.problemas("Faz o Pix pro fulano@exemplo.com", self.HIST, set()))
        self.assertTrue(validador.problemas("Pix no CPF 123.456.789-00", self.HIST, set()))

    def test_pode_falar_de_pix_sem_chave(self):
        # "a loja manda a chave" era barrado e o cliente ficava sem o número do pedido
        self.assertEqual(validador.problemas("A loja vai te mandar a chave Pix em seguida.", self.HIST, set()), [])

    def test_formato_whatsapp(self):
        texto = "**Resumo**\n| Item | Total |\n|---|---|\n| Banana | R$ 11,98 |"
        self.assertEqual(validador.formatar_whatsapp(texto), "*Resumo*\n• Item · Total\n• Banana · R$ 11,98")


class TestAdmin(unittest.TestCase):
    def setUp(self):
        self.con = banco.conectar(":memory:")
        self.s = Sessao(cliente="5588999991234", nome_perfil="Maria")
        executar("adicionar_item", {"produto": "tomate", "quantidade": 3}, self.s, self.con, SEXTA_10H)
        confirmar(self.s, self.con, "retirada")
        executar("finalizar_pedido", {"nome": "Maria", "tipo_entrega": "retirada",
                                      "ponto_retirada": "ponto1", "pagamento": "cartao"},
                 self.s, self.con, SEXTA_10H)

    def test_ok_avisa_cliente(self):
        msgs = admin.processar("#ok 1", self.con, {})
        self.assertEqual(msgs[0][0], "5588999991234")
        self.assertIn("confirmado", msgs[0][1])
        self.assertEqual(banco.pedido(self.con, 1)["status"], "confirmado")

    def test_saiu_retirada(self):
        msgs = admin.processar("#saiu 1", self.con, {})
        self.assertIn("pronto para retirada", msgs[0][1])

    def test_pedido_inexistente(self):
        self.assertIn("não encontrado", admin.processar("#ok 99", self.con, {})[0][1])


class TestWhatsApp(unittest.TestCase):
    def test_nono_digito(self):
        self.assertTrue(wa.mesmo_numero("5588999991234", "558899991234"))
        self.assertFalse(wa.mesmo_numero("5588999991234", "5588999990000"))

    def test_assinatura(self):
        corpo = b'{"a":1}'
        sig = "sha256=" + hmac.new(b"segredo", corpo, hashlib.sha256).hexdigest()
        self.assertTrue(wa.assinatura_valida(corpo, sig, "segredo"))
        self.assertFalse(wa.assinatura_valida(corpo, "sha256=errado", "segredo"))
        self.assertFalse(wa.assinatura_valida(corpo, sig, ""))  # sem chave secreta não aceita nada

    def test_extrai_mensagens(self):
        payload = {"entry": [{"changes": [{"value": {
            "contacts": [{"wa_id": "5588999991234", "profile": {"name": "Maria"}}],
            "messages": [
                {"id": "w1", "from": "5588999991234", "type": "text", "text": {"body": "oi"}},
                {"id": "w2", "from": "5588999991234", "type": "audio", "audio": {"id": "m1"}}]}}]}]}
        msgs = wa.extrair_mensagens(payload)
        self.assertEqual(msgs[0]["texto"], "oi")
        self.assertEqual(msgs[0]["nome"], "Maria")
        self.assertEqual(msgs[1]["audio_id"], "m1")

    def test_ignora_status(self):
        payload = {"entry": [{"changes": [{"value": {"statuses": [{"status": "delivered"}]}}]}]}
        self.assertEqual(wa.extrair_mensagens(payload), [])
        self.assertEqual(wa.extrair_falhas(payload), [])

    def test_pega_falha_de_entrega(self):
        payload = {"entry": [{"changes": [{"value": {"statuses": [{
            "status": "failed", "recipient_id": "5588999991234",
            "errors": [{"code": 131026, "title": "Message undeliverable"}]}]}}]}]}
        self.assertEqual(wa.extrair_falhas(payload),
                         [{"para": "5588999991234", "codigo": 131026, "motivo": "Message undeliverable"}])


class TestPaginaTeste(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        os.environ.update(SENHA_PAINEL="senha-teste", ADMIN_NUMEROS="5588999990000")
        os.environ.setdefault("LLM_API_KEY", "x")
        banco.CAMINHO = ":memory:"
        from fastapi.testclient import TestClient
        import app
        cls.cli = TestClient(app.app)

    def test_senha_errada(self):
        r = self.cli.post("/teste/enviar", json={"senha": "errada", "quem": "cliente", "texto": "oi"})
        self.assertEqual(r.status_code, 403)

    def test_comando_do_dono(self):
        r = self.cli.post("/teste/enviar", json={"senha": "senha-teste", "quem": "dono", "texto": "#pedidos"})
        self.assertEqual(r.json()["mensagens"], [{"para": "dono", "texto": "Nenhum pedido hoje ainda."}])

    def test_pagina_abre(self):
        self.assertIn("JVS Frutas e Verduras", self.cli.get("/teste").text)


if __name__ == "__main__":
    unittest.main()

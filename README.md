# Atendente virtual da JVS Frutas e Verduras (WhatsApp + IA)

Agente de IA que atende os clientes da **JVS Frutas e Verduras** (Itapipoca-CE) pelo **WhatsApp oficial
(Cloud API)**: informa preços e horários, monta o pedido, fecha com entrega ou retirada e avisa o dono
no WhatsApp dele.

## O que ele faz

- Responde preço e disponibilidade a partir de uma **planilha do Google** que o dono atualiza pelo celular
- Entende pedidos como "meio quilo de tomate e 2 alfaces", **inclusive por áudio**
- Monta o carrinho e calcula os totais **no código** (a IA nunca inventa preço)
- Entrega **grátis a partir de R$ 20** (abaixo disso, taxa de R$ 6 e a IA sugere produtos para completar).
  Retirada é sempre grátis. Confere os horários das duas lojas e se cada uma está aberta agora
- Fecha o pedido (entrega ou retirada, nome, endereço, pagamento, troco, chave Pix) e manda tudo organizado pro dono
- O dono confirma pelo próprio WhatsApp (`#ok 12`, `#saiu 12`), e o cliente é avisado na hora
- **Passa para uma pessoa** quando o cliente pede, reclama, quer desconto ou encomenda grande, mandando um resumo
- **Painel web** com os pedidos do dia, vendas, transferências e custo da IA

## Decisões técnicas

| Decisão | Motivo |
|---|---|
| Preços e totais calculados em `carrinho.py` com `Decimal` | Modelos de linguagem erram contas e inventam valores |
| Toda resposta passa pelo `validador.py` antes de sair | Barra preço inventado ou trocado, número de pedido e chave Pix falsos; a IA refaz a resposta |
| Pedido só fecha se o cliente viu o resumo numa mensagem anterior | A IA não fecha pedido sem o cliente confirmar |
| A IA não consegue adicionar produto que o cliente não pediu | Nos testes ela colocou item sozinha para bater o valor da entrega grátis |
| A IA só acessa produtos pelas ferramentas (`ferramentas.py`) | Não oferece produto que não existe ou está em falta |
| Horário "aberto agora" calculado em `horarios.py` (fuso de Fortaleza) | A IA não sabe que horas são |
| Verificação da assinatura `X-Hub-Signature-256` (sem a chave, recusa tudo) | Ninguém consegue fingir ser a Meta e usar os comandos do dono |
| Mensagens duplicadas ignoradas pelo ID | A Meta pode reenviar o mesmo webhook |
| Uma trava por cliente | Duas mensagens seguidas não bagunçam o carrinho |
| Números mascarados nos logs (`5588*****1234`) | LGPD |
| Tratamento do 9º dígito dos celulares do Brasil | O WhatsApp às vezes identifica o número sem o 9 |

## Arquitetura

```
Cliente no WhatsApp ──> Meta (Cloud API) ──webhook──> app.py (FastAPI)
                                                        │
                       ┌──────── comandos # do dono ────┤
                       v                                v
                   admin.py                   agente.py ──> IA (Groq) + Whisper (áudio)
                       │                                │ function calling + validador.py
                       v                                v
                   banco.py (SQLite) <──────── ferramentas.py ──> catalogo.py (planilha)
                                                        ├──> carrinho.py (totais)
                                                        └──> horarios.py
```

---

## Passo a passo para colocar no ar

### 1. Planilha de preços
1. Importe o `produtos.csv` no Google Planilhas. Colunas: `produto, categoria, unidade, preco, disponivel`.
2. Troque pelos produtos e preços reais. Em `disponivel`, use `sim` ou `não`.
3. **Arquivo > Compartilhar > Publicar na Web**, escolha a aba e **CSV**, e copie o link para `PLANILHA_URL`.
4. Depois de mudar preços (segunda e quinta), o bot pega a versão nova em até 5 minutos, ou na hora com `#precos`.

> A planilha publicada fica visível para quem tiver o link. Coloque nela só produtos e preços.

### 2. IA
Crie uma chave na Groq (console.groq.com). Ela tem o modelo de conversa (`openai/gpt-oss-120b`) e o Whisper para os áudios.
O plano grátis tem limite de 200 mil tokens por dia (umas 25-30 mensagens); para a loja de verdade precisa do plano pago.

### 3. App na Meta (WhatsApp Cloud API)
1. Acesse **developers.facebook.com**, crie um app do tipo **Empresa** e adicione o produto **WhatsApp**.
2. Em **WhatsApp > API Setup** você recebe um **número de teste**, o **Phone number ID** e um **token temporário** (vale 24h).
   Cadastre ali os números que vão testar (o número de teste só fala com poucos números cadastrados).
3. Copie a **chave secreta do app** em *Configurações do app > Básico*. Ela é obrigatória: sem ela o webhook recusa
   qualquer requisição, porque não tem como saber se veio mesmo da Meta.
4. Preencha o `.env` (copie de `.env.example`).

### 4. Rodar e expor o webhook
```bash
python -m venv .venv
.venv\Scripts\activate            # Windows (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env            # Linux/Mac: cp .env.example .env
uvicorn app:app --host 0.0.0.0 --port 8000
```
A Meta precisa de um endereço **https público**. Para testar no seu PC, use um túnel:
`cloudflared tunnel --url http://localhost:8000` (ou ngrok). Ele mostra um endereço `https://...`.

Em **WhatsApp > Configuração > Webhook**:
- URL de callback: `https://SEU-ENDERECO/webhook`
- Token de verificação: o mesmo de `WEBHOOK_VERIFY_TOKEN`
- Assine o campo **messages**

Mande "oi" para o número de teste. Pronto!

### 5. Produção (clientes reais)
- **Número:** use um chip só para o bot. Um número que está no app do WhatsApp precisa sair dele antes.
- **Token permanente:** crie um *Usuário do sistema* no Gerenciador de Negócios da Meta e gere o token com as permissões do WhatsApp.
- **Verificação da empresa** no Gerenciador de Negócios, para aumentar os limites e mostrar o nome da loja.
- **Custos (regra desde 01/10/2026):** cada número tem **1.000 respostas grátis por mês**. Depois disso, a Meta
  cobra por mensagem, e é preciso ter uma forma de pagamento cadastrada. Acompanhe pelo `#stats`.
- **Hospedagem:** precisa ficar ligado 24h com https (Render, Railway, VPS...). Planos gratuitos podem
  "dormir" e apagar o banco SQLite a cada atualização. Para uso real, prefira um plano pago barato ou um VPS.

### Importante: avisos para o dono
O WhatsApp só deixa o bot mandar mensagem livre para quem falou com ele nas **últimas 24h**.
Por isso, o dono deve mandar qualquer coisa para o número do bot ao abrir a loja (ex.: `#pedidos`).
Os comandos `#ok`/`#saiu` já renovam essa janela. Se um aviso não chegar, o pedido continua no **painel**:
`https://SEU-ENDERECO/painel?senha=SUA_SENHA`.

## Comandos do dono (pelo WhatsApp, do número em `ADMIN_NUMEROS`)

| Comando | O que faz |
|---|---|
| `#pedidos` | Lista os pedidos de hoje |
| `#ok 12` | Confirma o pedido 12 e avisa o cliente |
| `#saiu 12` | Avisa que saiu para entrega / está pronto para retirada |
| `#cancelar 12 motivo` | Cancela e avisa o cliente |
| `#r 5588... mensagem` | Responde um cliente que foi transferido |
| `#bot 5588...` | Devolve o cliente para o robô |
| `#precos` | Recarrega a planilha |
| `#stats` | Números do dia |
| `#meuid` | Mostra seu número do jeito que o WhatsApp enxerga (qualquer pessoa pode usar) |

## Testar sem o WhatsApp

Com o servidor rodando, abra `http://localhost:8000/teste` (pede a `SENHA_PAINEL`). É um chat com cara de
WhatsApp: de um lado você é o cliente, do outro chegam os avisos do dono, onde dá para usar `#ok`, `#saiu` etc.
Usa a mesma IA e o mesmo código do webhook, só não passa pela Meta. Bom para testar e para mostrar o projeto.

No terminal também dá: `python testar_terminal.py`.

## Testes
```bash
python -m unittest discover tests
```
52 testes cobrindo catálogo, carrinho, taxa de entrega, horários, fechamento de pedido, validador, comandos do dono, webhook e página de teste.
Vários deles vieram de erros que a IA cometeu nos testes de conversa.


## Próximos passos
- [ ] Botões e listas interativas do WhatsApp para escolher produtos
- [ ] Salvar sessões no banco (hoje ficam na memória e se perdem se o servidor reiniciar)
- [ ] Template aprovado pela Meta para avisar o dono fora da janela de 24h
- [ ] Ler comprovante de Pix enviado como imagem
- [ ] Relatório semanal de produtos mais pedidos

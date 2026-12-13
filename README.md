# Revenda Radar 📡

Monitor de preços para **revenda de iPhones, celulares, relógios digitais e
fones**. Ele coleta ofertas em várias lojas, compara com a mediana do mercado e
com o histórico — e, **antes de avisar**, investiga *por que* aquele preço está
abaixo do comum. O alerta chega no Telegram com a explicação e uma nota de risco
de 0 a 100.

> O objetivo não é achar “o menor preço”. É achar o menor preço **explicável** e
> separar oportunidade real de anúncio suspeito, usado disfarçado, vitrine,
> importado, cupom condicionado ou erro de preço.

---

## O que ele faz

1. **Catálogo curado de 31 buscas** (8 iPhone, 8 celulares, 7 relógios, 8 fones).
2. **Coleta ao vivo** em KaBuM, Carrefour, AliExpress, Buscapé e Zoom.
3. **Matching rigoroso**: rejeita acessórios, peças (placa-mãe, OEM display,
   “display …”, “estojo …”, “para <marca>”), geração/edição errada
   (`16e` ≠ `16`, `S24+` ≠ `S24`), armazenamento diferente, tamanho de relógio
   diferente e preço absurdo.
4. **Estatística de mercado** por produto e condição (`new`): mediana, piso,
   quantidade de ofertas e vendedores. Agregadores (Buscapé/Zoom) são
   deduplicados por vendedor + total.
5. **Investigação do desconto** com sinais de título, vendedor, condição, preço,
   histórico e (opcionalmente) texto da página do produto.
6. **Alerta no Telegram** com foto do produto, preço total, mediana, percentual
   abaixo, motivos, pontos de atenção e link. Veredito `avoid` é **bloqueado** e
   não é enviado como oferta.
7. **Descoberta de modelos novos**: a cada 6h, buscas amplas nas lojas revelam
   celulares/relógios/fones fora do catálogo. Só entra modelo visto com pelo
   menos 2 vendedores e título sem acessório/peça/avaria (máx. 2 por rodada,
   até 40 automáticos).
8. **Resumo no Telegram em toda rodada sem alerta**: produtos checados, ofertas
   vistas, novas ofertas, modelos descobertos e erros de loja. Você sabe que
   está funcionando mesmo quando não há oportunidade.
9. **Dashboard Streamlit** com ofertas, oportunidades, suspeitas, histórico,
   catálogo e configurações.

## Como o preço é comparado

- **Usado, recondicionado e open box nunca entram na mediana de produto novo.**
  Eles são armazenados e aparecem no dashboard, mas não geram alerta de
  oportunidade.
- O alerta usa sempre o **melhor anúncio novo** do produto. Um usado mais barato
  não pode “esconder” a oferta nova.
- O total considerado é `preço − cupom + frete + imposto estimado`.
  Frete desconhecido fica como “não cotado” (não vira zero).
- Importados (AliExpress) recebem estimativa de imposto de importação e ICMS,
  configuráveis no `.env`.

## Como o motivo é investigado

Sinais que **explicam** o preço baixo (reduzem ou contextualizam o risco):

- usado / seminovo, recondicionado, open box / vitrine;
- liquidação, outlet, queima de estoque, últimas unidades;
- cupom, Pix, boleto, app, primeira compra;
- produto importado (com imposto estimado);
- garantia e nota fiscal informadas (reduzem o risco, mas **não** explicam
  sozinhas um desconto grande);
- mínima histórica com pelo menos 5 coletas ao longo de 24h+.

Sinais de **atenção** (aumentam o risco):

- avaria, peça, sucata, “sem Face ID”;
- sem garantia, sem nota fiscal, sem caixa/acessórios;
- vendedor de marketplace sem reputação, poucas vendas/avaliações;
- vinculado a plano/operadora/fidelidade;
- leilão;
- kit/combo que pode não ser o produto isolado;
- **desconto sem motivo identificado**;
- preço muito abaixo do piso do mercado.

Faixas de veredito:

| Risco | Veredito | Ação |
|---|---|---|
| 0–24 | `legit` — preço explicado | alerta enviado |
| 25–54 | `attention` — confira antes | alerta enviado com ressalvas |
| 55–100 | `avoid` — suspeita | armazenado como `blocked`, **não enviado** |

## Instalação

Requer Python 3.11+.

```powershell
cd D:\REVENDA
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# edite o .env e coloque o token do bot
```

### Variáveis principais

```dotenv
REVENDA_TELEGRAM_BOT_TOKEN=123456:ABC...
REVENDA_TELEGRAM_CHAT_ID=
REVENDA_PRICE_DROP_THRESHOLD=0.15
REVENDA_HISTORICAL_DROP_THRESHOLD=0.20
REVENDA_MIN_OFFERS=3
REVENDA_MIN_STORES=2
REVENDA_ALERT_COOLDOWN_HOURS=12
REVENDA_MARKET_WINDOW_DAYS=30
REVENDA_BATCH_SIZE=8
REVENDA_REQUEST_DELAY=0.8
REVENDA_DEEP_CHECK=true
REVENDA_MAX_DEEP_CHECK_PER_RUN=12
# Descoberta automática de modelos fora do catálogo
REVENDA_DISCOVERY=true
REVENDA_DISCOVERY_INTERVAL_MINUTES=360
REVENDA_DISCOVERY_MAX_NEW=2
REVENDA_DISCOVERY_MAX_PRODUCTS=40
REVENDA_DISCOVERY_QUERIES=3
REVENDA_IMPORT_TAX_RATE=0.20
REVENDA_IMPORT_ICMS_RATE=0.17
# Opcional: a API do Mercado Livre exige OAuth
REVENDA_ML_ACCESS_TOKEN=
```

> **Segurança:** o `.env` está no `.gitignore`. Nunca commite o token. Se um
> token vazar, revogue no BotFather e gere outro.

## Uso

```powershell
python -m app.cli init          # cria banco + catálogo
python -m app.cli doctor        # testa banco, lojas e Telegram
python -m app.cli catalog       # lista as 31 buscas
python -m app.cli collect --limit 8
python -m app.cli latest --limit 40
python -m app.cli check-alerts
python -m app.cli alerts
python -m app.cli dashboard
python -m app.cli run --interval 60 --batch 8
```

Também funciona como pacote:

```powershell
python -m pip install -e .
revenda doctor
```

### Telegram

1. Abra o Telegram e mande `/start` para o seu bot.
2. Descubra e salve o `chat_id`:

```powershell
python -m app.cli telegram-discover --save
python -m app.cli telegram-test
```

Sem `chat_id`, os alertas ficam como `pending` no banco e são enviados quando o
chat for configurado.

Para enviar em um grupo, adicione o bot ao grupo, mande
`/start@revendabotbotbot` nele, liste os chats e salve o id do grupo:
```powershell
python -m app.cli telegram-discover
python -m app.cli telegram-discover --save --chat-id -1001234567890
python -m app.cli telegram-test
```

### Agendamento automático (Windows)

A forma recomendada é uma tarefa no **Task Scheduler**. Ela roda mesmo com o
terminal fechado, desde que o PC esteja ligado e o usuário esteja logado.
```powershell
# configuração atual: a cada 30 min, 4 produtos por rodada
powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Limit 4 -EveryMinutes 30

# a cada 2h, 8 produtos por rodada
powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Limit 8 -EveryHours 2

# testar agora / ver a próxima execução
schtasks /Run /TN "Revenda Radar"
schtasks /Query /TN "Revenda Radar" /V /FO LIST

# remover
schtasks /Delete /TN "Revenda Radar" /F
```
O log fica em `data\collect.log`. O agendador prioriza os produtos coletados há
mais tempo, então cada produto é revisitado a cada ciclo completo do catálogo:
com 4 produtos/30 min (8/h), os 31 produtos levam ~4 horas por volta; com
8/2h (4/h), ~8 horas. `-EveryMinutes` tem prioridade sobre `-EveryHours`.

Ritmo seguro observado: até ~8 buscas/hora (4 produtos/30 min). Acima disso o
risco de captcha cresce, principalmente no AliExpress. Para varrer todos os 31
por rodada (`-Limit 31`), o volume de requisições sobe muito — use só se as
lojas não bloquearem.

A tarefa é configurada para rodar **na bateria**, **acordar o PC** se ele estiver
dormindo e **executar na próxima oportunidade** se uma rodada for perdida. Ela
continua exigindo o usuário logado (tela bloqueada pode); para rodar deslogado
seria preciso salvar a senha do Windows ou usar uma VPS.

A tarefa chama `wscript.exe` → `scripts\collect_hidden.vbs`, que inicia o
PowerShell **sem console** e retorna na hora. Sem isso, a coleta herdava o
console que a disparou e morria (`0xC000013A`) quando o terminal fechava. Pode
fechar o terminal, o opencode ou fazer logoff que a próxima execução agendada
continua normal.

Alternativa para deixar um processo contínuo (precisa do terminal aberto):
```powershell
python -m app.cli run --interval 120 --batch 8
```

Para operar 24/7 de verdade, com o PC desligado/deslogado, o ideal é rodar em
um servidor/VPS (ou configurar a tarefa para “executar estando o usuário
conectado ou não”, o que exige salvar a senha do Windows).

### Dashboard

```powershell
python -m app.cli dashboard
# http://localhost:8501
```

Abas: **Ofertas**, **Oportunidades**, **Suspeitas**, **Histórico**, **Catálogo**,
**Config**.

## Testes

```powershell
python -m pytest -q
```

A suíte cobre preços, matching, estatística de mercado, investigação, regras de
alerta, parsers das lojas, catálogo, banco e formatação do Telegram.

## Estrutura

```
app/
  config.py         configurações via .env
  db.py             SQLite + SQLAlchemy, sessão, settings
  models.py         Product, WatchItem, Listing, PriceSnapshot,
                    Investigation, Alert, Coupon, Setting, StoreError
  pricing.py        parse BRL, total, imposto de importação
  matching.py       normalização, GTIN, storage, edição, acessórios/peças
  market.py         mediana/piso/histórico e deduplicação de agregadores
  investigation.py  motor de motivo/risco (coração do sistema)
  alerts.py         regras, cooldown, criação e envio
  telegram.py       cliente, descoberta de chat e mensagem HTML
  collection.py     pipeline de coleta → matching → snapshot → investigação
  discovery.py      descoberta de modelos fora do catálogo
  catalog.py        31 buscas curadas
  collectors/       kabum, carrefour, aliexpress, buscape, mercadolivre
  search.py         busca avulsa sem gravar
  scheduler.py      rodadas contínuas com priorização
  doctor.py         diagnóstico
  cli.py            comandos `revenda`
dashboard/app.py    interface Streamlit
scripts/            tarefa agendada do Windows (30 min, sem console)
tests/              95 testes
```

## Limitações conhecidas

- **Mercado Livre** está implementado, mas desativado sem token OAuth
  (`REVENDA_ML_ACCESS_TOKEN`).
- **Amazon** não tem coletor direto (a página bloqueia requisições simples).
  Ofertas da Amazon aparecem via Buscapé/Zoom.
- **Frete** não é cotado por CEP em todas as lojas; quando desconhecido, o total
  não inclui frete.
- **Imposto de importação** é uma estimativa configurável, não o valor final da
  Receita.
- **Preço é volátil**: confira sempre o anúncio, o vendedor e a condição antes de
  comprar. Este projeto é uma ferramenta de apoio, não garantia de negócio.
- As lojas podem mudar o HTML/JSON a qualquer momento; rode `doctor` para
  detectar quebras.
- **AliExpress** pode responder com captcha/anti-bot após muitas buscas
  seguidas. O coletor detecta isso como bloqueio temporário, registra o erro e
  segue com as outras lojas; `doctor` mostra `[AVISO]` em vez de falhar.

## Licença

Uso pessoal. Respeite os termos de uso de cada loja e não sobrecarregue os sites
(o coletor já aplica atraso entre requisições).

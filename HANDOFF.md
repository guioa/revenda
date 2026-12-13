# HANDOFF — Revenda Radar

> Arquivo de continuidade. Se o contexto do modelo atual acabar, leia este arquivo
> primeiro. Ele contém o estado, as decisões e os próximos passos exatos.
> Atualizado em: 2026-12-12 (após correções de matching e docs).

## 1. Objetivo do projeto

Sistema de monitoramento de preços para revenda de **iPhones, celulares,
relógios digitais e fones**. Ele coleta ofertas em várias lojas, compara com a
mediana do mercado/histórico e, **antes de alertar**, investiga o motivo do preço
estar abaixo do comum (usado, vitrine, cupom, importado, vendedor sem reputação,
avaria, peça, erro de preço/golpe etc.). O alerta vai para o Telegram com a
explicação e o risco (0–100).

- Repositório: `https://github.com/guioa/revenda.git`
- Pasta local: `D:\REVENDA`
- Python: `C:\Users\Usuario\AppData\Local\Programs\Python\Python312\python.exe`
- Git: `C:\Program Files\Git\cmd\git.exe`
- GitHub CLI: `C:\Program Files\GitHub CLI\gh.exe` (NÃO autenticado no momento)
- Token do Telegram: está em `D:\REVENDA\.env` (gitignored). **Nunca commitar.**
- Bot: `@revendabotbotbot` (validado via `getMe`).
- `chat_id`: `-5539749801` (grupo “REVENDA”) salvo em `settings`;
  `telegram-test` OK, inclusive foto. Para trocar de chat, apagar a setting
  `telegram_chat_id` e rodar `python -m app.cli telegram-discover --save
  --chat-id <id>` de novo.

## 2. O que já está construído

### Núcleo
- `app/config.py` — settings via `.env`, thresholds, batch, taxas de importação.
- `app/db.py` — SQLite WAL, `SessionLocal`, `init_db`, migração leve, settings.
- `app/models.py` — Product, WatchItem, Listing, PriceSnapshot, Investigation,
  Alert, Coupon, Setting, StoreError.
- `app/pricing.py` — `parse_brl`, total (preço − cupom + frete + imposto),
  imposto de importação estimado.
- `app/matching.py` — normalização, GTIN, storage, edição (Pro/Pro Max/Ultra/…),
  tamanho em mm, rejeição de acessórios/peças, condição (novo/usado/vitrine).
- `app/market.py` — mediana/piso/mínimo histórico; deduplica agregadores por
  (vendedor, total).
- `app/investigation.py` — **coração**: sinais no título, vendedor, preço,
  histórico e página do produto; score/veredito/explicação.
- `app/alerts.py` — regras `below_market`, `historical_low`, `target_price`,
  cooldown, criação e envio de alertas.
- `app/telegram.py` — cliente, descoberta de chat, mensagem HTML.
- `app/collection.py` — orquestra busca → matching → snapshot → investigação →
  alerta; relatório da rodada.
- `app/catalog.py` — 31 buscas curadas (8 iPhone, 8 celular, 7 relógio, 8 fone).
- `app/search.py`, `app/doctor.py`, `app/scheduler.py`, `app/cli.py`.
- `dashboard/app.py` — Streamlit escuro com abas Ofertas, Oportunidades,
  Suspeitas, Histórico, Catálogo, Config.
- `tests/` — 95 testes passando (última execução: `95 passed`).
- `README.md`, `STEPS.md`, `.env.example`, `.gitignore`, `requirements.txt`,
  `pyproject.toml`, `.streamlit/config.toml`.

### Lojas funcionando (teste ao vivo)
- KaBuM (HTML + `__NEXT_DATA__`) — inclusive marketplace/usados.
- Carrefour (VTEX Intelligent Search JSON) — inclusive vitrine/usados.
- AliExpress (HTML + `itemList` embutido) — importado, imposto estimado.
- Buscapé (HTML + `__NEXT_DATA__`, agregador) — vendedor real em `bestOffer`.
- Zoom (mesma plataforma do Buscapé).
- Mercado Livre — adaptador opcional por token OAuth (`REVENDA_ML_ACCESS_TOKEN`);
  sem token fica desativado. API pública retorna 403 sem auth.

### Estado do banco local
- `data/revenda.db` recriado do zero após todas as correções de matching.
- Coleta completa dos 31 produtos em 4 lotes (`--limit 8/8/8/7 --no-send`):
  2.567 ofertas vistas, 374 anúncios compatíveis/snapshots, 0 alertas enviados.
- 9 alertas gerados: 7 enviados (`sent`) + 2 `blocked` (suspeita).
  - `pending`: iPhone 14 128GB (R$ 2.829), iPhone 15 128GB (R$ 3.498,99),
    iPhone 16 128GB (R$ 4.229,90), Moto G84 256GB (R$ 2.034,80),
    JBL Tune 520BT (R$ 214,90), Sony WH-1000XM5 (R$ 1.881) e
    QCY T13 (R$ 148,63).
  - `blocked`: Apple Watch SE 2 40mm (risco 56) e AirPods 4 (risco 62).
- iPhone 14 tem só 3 ofertas/2 vendedores; o alerta inclui “poucas ofertas para
  comparar” e a faixa mínima–máxima.
- AliExpress entrou em bloqueio anti-bot no fim da rodada (15 buscas sem
  `itemList`); `doctor` mostra `[AVISO]` e as demais lojas seguem OK.
- `data/revenda.db` é **local e gitignored**; não faz parte do commit.

## 3. Decisões importantes

1. **Nunca comparar usado com novo.** `market_stats(condition="new")`; usados e
   vitrine aparecem no dashboard, mas não geram alerta de oportunidade.
2. **Investigar antes de alertar.** Todo alerta leva explicação + risco. Ofertas
   com veredito `avoid` ficam `blocked` (não são enviadas como oferta).
3. **Deduplicar agregadores.** Buscapé/Zoom repetem o mesmo vendedor/preço; a
   mediana conta uma vez por (vendedor, total).
4. **Frete desconhecido não vira 0.** Fica `None` e aparece “frete não cotado”.
5. **Imposto de importação** padrão 20% + ICMS 17% por dentro para AliExpress.
6. **Segredos fora do Git.** Token apenas no `.env` local; `.env` no `.gitignore`.
7. **Coleta em lotes.** `--limit` e scheduler priorizam produtos nunca coletados
   ou coletados há mais tempo, para não sobrecarregar as lojas.

## 4. Pendências / próximos passos

### Concluído nesta rodada
- [x] Alerta sempre pelo melhor candidato **NOVO**; usado não esconde oferta nova.
- [x] Investigar todos os candidatos (sem deep check) para o dashboard.
- [x] `recheck_alerts` usa `best_new_snapshot` (novo, disponível, janela).
- [x] Matching corrigido: iPhone 16e ≠ iPhone 16 (inclusive “16e A3212 eSIM”),
  S24+ ≠ S24, peças/OEM/placa-mãe, títulos iniciados por “Display/Estojo/
  Adequado para” e “para <marca>” rejeitados, piso de preço por categoria.
- [x] Alerta avisa “poucas ofertas para comparar” quando há menos de 5 ofertas.
- [x] Exibição da faixa mínima–máxima na mensagem do Telegram.
- [x] `nota fiscal`/`garantia` reduzem risco, mas não explicam desconto grande.
- [x] `discover_chat_ids` aceita lista de updates do Telegram (bug corrigido).
- [x] Dashboard validado com `AppTest` (0 exceções, 6 abas).
- [x] Revisão independente aplicada: condição real da loja, disponibilidade do
  snapshot mais recente, bloqueio de avaria/preço no chão, revalidação no
  envio, anti-SSRF, token fora do log, matching de títulos colados/ANC.
- [x] `README.md`, `STEPS.md` e `HANDOFF.md` criados/atualizados.
- [x] Git inicializado, remote `origin` configurado, branch `main`.

### Pendente
- [x] Coleta completa dos 31 produtos (4 lotes, 2.567 ofertas vistas).
- [x] Commit e push para `https://github.com/guioa/revenda.git` (commit
  `c7124f6`, branch `main`).
- [x] Descobrir `chat_id` do Telegram: `/start` enviado; grupo “REVENDA”
  (`-5539749801`) salvo e `telegram-test` entregue, inclusive com foto.
- [x] Alertas com foto do produto (`sendPhoto`): imagem baixada pelo app e
  enviada por upload; fallback automático para texto.
- [x] Tarefa Windows “Revenda Radar”: a cada **30 min, 4 produtos por rodada**
  (`scripts/install_task.ps1 -Limit 4 -EveryMinutes 30`), log em
  `data/collect.log`. Ciclo completo do catálogo em ~4h.
- [x] Coleta desacoplada do console (`wscript` + `collect_hidden.vbs`); validada
  sobrevivendo ao fechamento do shell (`exit=0`).
- [x] Matching de RAM corrigido e validado ao vivo (Moto G84: 0 → 11 matches).
- [x] Pipeline validado ponta a ponta: `collect(query='iphone 13 128gb')` criou
  1 snapshot novo. Rodadas com “0 compatíveis” eram dedupe de 8h, não erro.
- [x] Descoberta automática de modelos fora do catálogo (`app/discovery.py`,
  a cada 6h, 2 por rodada, 2+ vendedores) e resumo no Telegram em toda rodada
  sem alerta. Validada ao vivo: adicionou **iPhone 17 256GB** e **iPhone 17 Pro
  256GB**; 33 produtos no total.
- [ ] Opcional: adicionar Amazon via Playwright e/ou Mercado Livre com OAuth.

## 5. Comandos exatos

```powershell
$env:PATH="C:\Users\Usuario\AppData\Local\Programs\Python\Python312;C:\Users\Usuario\AppData\Local\Programs\Python\Python312\Scripts;C:\Program Files\Git\cmd;C:\Program Files\GitHub CLI;$env:PATH"
cd D:\REVENDA
python -m app.cli init
python -m app.cli doctor
python -m app.cli collect --limit 8
python -m app.cli latest --limit 40
python -m app.cli check-alerts
python -m app.cli alerts
python -m app.cli dashboard
python -m pytest -q
```

Agendamento (Windows, configuração atual: 4 produtos a cada 30 min):
```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Limit 4 -EveryMinutes 30
powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Limit 8 -EveryHours 2
schtasks /Run /TN "Revenda Radar"
schtasks /Query /TN "Revenda Radar" /V /FO LIST
schtasks /Delete /TN "Revenda Radar" /F
```
A tarefa roda somente com o PC ligado e o usuário logado. Para 24/7 real, usar
VPS ou configurar a tarefa para rodar “estando o usuário conectado ou não”.
A tarefa foi ajustada para rodar na bateria, acordar o PC (`WakeToRun`) e
recuperar execuções perdidas (`StartWhenAvailable`).

Telegram:
```powershell
# usuário envia /start para @revendabotbotbot no Telegram
python -m app.cli telegram-discover --save
python -m app.cli telegram-test
```

Para enviar em um grupo: adicione o bot ao grupo, mande
`/start@revendabotbotbot` nele e salve o id do grupo:
```powershell
python -m app.cli telegram-discover
python -m app.cli telegram-discover --save --chat-id -1001234567890
python -m app.cli telegram-test
```

Git:
```powershell
git init
git remote add origin https://github.com/guioa/revenda.git
git add .
git commit -m "feat: monitor de precos com investigacao de ofertas"
git push -u origin main
```

## 6. Testes e validação

- `python -m pytest -q` → **95 passed**.
- Loja ao vivo (`doctor`): KaBuM, Carrefour, Buscapé e Zoom OK; AliExpress pode
  aparecer `[AVISO]` de captcha anti-bot (temporário, não quebra a coleta).
- Coleta real: 31 produtos (ver `alerts`/`latest` após a rodada completa).
- Dashboard: `AppTest` OK — 0 exceções, 6 abas, 8 métricas, 3 dataframes,
  6 botões.

## 7. Armadilhas já encontradas

- SQLAlchemy `str(engine.url)` codifica `D:` como `D%3A`; usar
  `engine.url.database` para criar a pasta do SQLite (já corrigido em `db.py`).
- Windows cp1252 quebra acentos/emoji no console; CLI chama
  `sys.stdout.reconfigure(encoding="utf-8")`.
- `detect_rules` precisa de `historical=None` default para testes.
- “Pro Max” precisa remover o trecho ao detectar edição, senão vira
  `{"pro","max"}` e rejeita produtos corretos.
- `iPhone 16e` era aceito como `iPhone 16` por substring; agora há checagem de
  letra colada ao modelo e edições compactas (S24Ultra, 16Plus).
- `+` só conta como edição quando gruda no modelo (S24+); “50MP + 8MP” e
  “vitrine + fone” não podem virar `plus`.
- Peças como “placa-mãe”, “OEM display”, “substituição” e “para Samsung/Apple”
  são rejeitadas antes da edição, para não casarem como aparelho.
- Títulos iniciados por “Estojo Rígido…”, “Display LCD…”, “Adequado para…”
  passaram a ser rejeitados; “estojo” no meio (“AirPods com estojo”) continua
  válido, pois é o produto real.
- Códigos de peça `A####` e “eSIM” são removidos antes de detectar `16e`, senão
  “16e A3212 eSIM” virava “16eesim” e passava como iPhone 16.
- Carrefour marca “Vitrine” como `openbox` antes de “usado” (decisão atual).
- AliExpress pode ter título com várias capacidades (128/256/512); o preço é o
  da menor, então o título só casa com o produto de menor capacidade.
- A condição declarada pela loja manda mais que o título; Buscapé/Zoom sem
  condição ficam `unknown` e não entram no mercado de novos.
- Disponibilidade é decidida pelo snapshot mais recente do anúncio; nunca cair
  para um preço antigo “disponível” de um anúncio que esgotou.
- Avaria declarada e preço no chão forçam `avoid` mesmo com “liquidação”.
- `httpx`/`httpcore` precisam ficar em `WARNING`; em `INFO` a URL do Telegram
  (`/bot<token>/`) vaza o token para o log.
- `_record_snapshot` ignora o mesmo anúncio com o mesmo preço/disponibilidade
  por 8h. Por isso uma rodada pode mostrar “0 compatíveis / 0 snapshots” sem
  erro: os anúncios já foram registrados há pouco. Preço diferente cria snapshot.
- `storage_values` remove a RAM antes de comparar capacidade (`256GB 8GB RAM`
  = 256GB) para não rejeitar anúncios de celular como multi-capacidade.
- `fetch_page_text` tem allowlist de domínios e só aceita `https` (anti-SSRF).
- `TelegramClient._call` devolve o `result` direto; `getUpdates` retorna lista e
  `discover_chat_ids` precisa aceitar lista (corrigido).
- O `chat_id` do Telegram não existe até o usuário mandar `/start`.
- `tests/test_db.py` chegou a conter o token real na asserção de máscara; foi
  trocado por um token falso. O token real fica **somente** no `.env`.

## 8. Arquivos que NÃO podem ser perdidos

- `.env` (local, não versionado) — token do bot.
- `data/revenda.db` (local, não versionado) — histórico coletado.
- `app/investigation.py` — lógica de motivo/risco.
- `app/matching.py` — evita alertas falsos.
- `app/collection.py` — pipeline.
- `dashboard/app.py` — interface.
- `tests/` — 95 testes.

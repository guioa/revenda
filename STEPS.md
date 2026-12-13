# STEPS — construção e revisão do Revenda Radar

Registro cronológico do que foi feito, por que, e como validar. Serve como
auditoria do projeto e guia para continuar.

## 1. Levantamento de ambiente

- Python 3.12 em `C:\Users\Usuario\AppData\Local\Programs\Python\Python312`.
- Git em `C:\Program Files\Git\cmd` e GitHub CLI em `C:\Program Files\GitHub CLI`.
- Dependências instaladas: `httpx`, `beautifulsoup4`, `lxml`, `sqlalchemy`,
  `python-dotenv`, `pytest`, `pytest-asyncio`, `pandas`, `streamlit`.
- Token do Telegram validado com `getMe`: bot `@revendabotbotbot`.
- Nenhum `chat_id` disponível ainda (é preciso enviar `/start` ao bot).

## 2. Arquitetura escolhida

- SQLite + SQLAlchemy 2.x, sem serviço externo.
- Coletores modulares por loja, retornando um `Offer` normalizado.
- Pipeline: busca → matching → snapshot → estatística de mercado → investigação
  → regra de alerta → Telegram.
- Dashboard Streamlit e CLI (`python -m app.cli ...`) sobre o mesmo banco.
- Testes com pytest e banco SQLite em memória.

## 3. Lojas e validação ao vivo

| Loja | Como coleta | Situação |
|---|---|---|
| KaBuM | HTML + `__NEXT_DATA__` | OK (inclui marketplace/usados) |
| Carrefour | JSON do Intelligent Search (VTEX) | OK (inclui vitrine/usados) |
| AliExpress | HTML + `itemList` embutido | OK (importado) |
| Buscapé | HTML + `__NEXT_DATA__` (Mosaico) | OK (agregador) |
| Zoom | mesma plataforma do Buscapé | OK (agregador) |
| Mercado Livre | API | implementado, desativado sem OAuth (403) |
| Amazon | — | 503 para requisição simples; aparece via Buscapé/Zoom |

Notas de extração:

- Buscapé/Zoom guardam o **vendedor real** em `bestOffer`; a loja é o agregador.
  A mediana deduplica por `(vendedor, total)` para não contar duas vezes.
- AliExpress pode listar várias capacidades no título
  (`128GB/256GB/512GB`); o matching aceita se a capacidade do produto estiver
  entre as citadas.
- Carrefour marca “Vitrine” como `openbox` antes de checar “usado”.
- KaBuM traz títulos `Usado - ...`, detectados como `used`.

## 4. Regras de negócio

- Só produto **novo** gera alerta de oportunidade.
- Usado/recondicionado/open box é armazenado e exibido, mas fica fora da mediana
  de novo e fora dos alertas.
- O alerta usa o **melhor anúncio novo**, não o menor total geral.
- `avoid` (risco ≥ 55) é salvo como `blocked` e não é enviado.
- Cooldown por produto + regra para não repetir alerta.
- Regras: `below_market`, `historical_low`, `target_price`.
- Mediana exige mínimo de ofertas e vendedores (`REVENDA_MIN_OFFERS` e
  `REVENDA_MIN_STORES`) — os valores agora são realmente aplicados em
  `detect_rules`, não apenas exibidos.
- Frete desconhecido fica `None`, não zero.
- Imposto de importação estimado (20% + ICMS 17% por dentro, configurável).

## 5. Correções e armadilhas encontradas

1. `alerts.py` tinha `*` duplicado na assinatura — corrigido.
2. `detect_rules` precisava de `historical=None` default — corrigido.
3. `str(engine.url)` codifica `D:` como `D%3A`; a pasta do SQLite passou a ser
   criada com `engine.url.database` — corrigido em `db.py`.
4. “Pro Max” era detectado como `{"pro","max"}` e rejeitava produtos corretos;
   a edição agora remove o trecho já encontrado.
5. `STORAGE_RE` não aceitava `1TB`; passou a aceitar 1–4 dígitos.
6. AliExpress casava pendrive/capinha como iPhone; foram adicionados tokens de
   acessório, rejeição de “para iPhone/celular” e piso de preço por categoria.
7. Investigação marcava “usado” duas vezes; agora o sinal de condição só entra
   se o título não trouxe o mesmo código.
8. `check-alerts` reavaliava o último snapshot geral e podia pegar usado; agora
   usa `best_new_snapshot` (novo, disponível, janela de mercado).
9. Dashboard não importava `app` quando executado via `AppTest`; a raiz do
   projeto é adicionada ao `sys.path`.
10. `datetime.utcnow()` foi substituído por `utcnow()` (UTC aware → naive).
11. Console Windows cp1252 quebrava emoji; a CLI reconfigura stdout/stderr para
    UTF-8.
12. `iPhone 16e` era aceito como `iPhone 16` por substring; agora há checagem de
    letra colada ao modelo. `S24+` passou a ser rejeitado como edição `plus`,
    mas `+` em “50MP + 8MP” não muda a edição.
13. Peças como “placa-mãe”, “OEM display”, “substituição” e “para Samsung/Apple”
    passaram a ser rejeitadas antes de comparar edição.
14. `discover_chat_ids` não lia a lista de `getUpdates`; agora aceita lista ou
    dicionário.
15. `REVENDA_MIN_OFFERS` / `REVENDA_MIN_STORES` passaram a valer de verdade em
    `detect_rules`.
16. `iPhone 16e` com código de peça no título (“16e A3212 eSIM”) escapava da
    checagem de variante; códigos `A####` e `eSIM` passaram a ser removidos
    antes da comparação.
17. Títulos que começam com peça/acessório (“Display LCD…”, “Estojo Rígido…”,
    “Adequado para…”) passaram a ser rejeitados antes do modelo.
18. Mercado com menos de 5 ofertas agora gera o aviso “poucas ofertas para
    comparar” no alerta (a mediana fica instável).
19. AliExpress passou a detectar a página de captcha/`punish` como
    `StoreBlocked` (bloqueio temporário); `doctor` mostra `[AVISO]` e continua.
20. A linha “Mediana … % abaixo” usava o desconto da regra (que pode ser mínimo
    histórico/preço-alvo); agora o percentual é sempre calculado sobre a mediana.
21. A condição declarada pela loja passou a valer (Buscapé/Zoom leem
    `hit.condition`). Agregador sem condição fica `unknown` e não entra no
    mercado de novos; `save_alert` recusa usado/recondicionado/open box.
22. Disponibilidade: o sistema escolhe o snapshot **mais recente** de cada
    anúncio e só depois exige que ele esteja disponível; não volta mais para um
    preço antigo de anúncio esgotado.
23. Avaria (`damage`, `page_damage`) e preço no chão (`extreme_floor`) agora
    forçam veredito `avoid` mesmo quando uma liquidação tenta explicar o preço.
24. `dispatch_pending` revalida a oferta antes de enviar (nova, disponível,
    snapshot com menos de 48h); alertas velhos ficam `failed` em vez de sair.
25. Um alerta `blocked` no mesmo snapshot não impede mais um alerta legítimo.
26. O mesmo anúncio no mesmo preço não repete alerta por 72h; só um preço menor
    reabre a oportunidade.
27. `httpx`/`httpcore` ficam em `WARNING`: a URL do Telegram com o token do bot
    não é mais escrita no `data/revenda.log`.
28. `fetch_page_text` só baixa `https` dos domínios das lojas monitoradas
    (bloqueia IP interno/loopback e redirecionamento para fora); o dashboard só
    aceita links/imagens `http(s)`.
29. Matching: títulos colados (`iPhone13`, `S24Ultra`) passam quando modelo/EAN
    conferem, “ANC” deixou de ser edição, `model_key` com “128 gb” não degenera
    para “iphone”, “sem defeito” não é avaria e título multi-capacidade só é
    aceito para a menor capacidade.
30. Suspeitas bloqueadas não duplicam: o mesmo produto/regra em 24h gera um
    único alerta `blocked`, e dois SKUs do mesmo vendedor/preço contam como uma.
    Se o mesmo snapshot virar legítimo depois, a linha bloqueada é reaproveitada
    como `pending` em vez de criar outra.
31. Alertas agora levam a **foto do produto** como legenda (`sendPhoto`). A
    imagem é baixada pelo próprio app e enviada por upload, porque CDs das lojas
    (Buscapé/Zoom) bloqueiam a busca feita pelo Telegram. Se a imagem falhar ou
    a legenda passar de 1.024 caracteres, o alerta cai para texto — a oferta
    nunca é perdida.
32. `telegram-discover --save --chat-id <id>` permite escolher o grupo (ou
    qualquer chat) em vez de salvar sempre o primeiro chat privado.
33. Agendamento no Windows: `scripts/install_task.ps1` aceita `-EveryMinutes`
    (prioritário) além de `-EveryHours`. Configuração atual: **4 produtos a cada
    30 min** (~8 buscas/h, ciclo completo em ~4h), rodando na bateria, acordando
    o PC e recuperando execuções perdidas. O `collect.ps1` chama o Python com
    `-u` e redirecionamento direto para `data/collect.log`, então o log mostra o
    progresso mesmo se o processo for interrompido.
34. A tarefa foi movida para `wscript.exe → scripts/collect_hidden.vbs`, que
    inicia o PowerShell escondido e retorna imediatamente. Antes, o processo
    herdava o console do terminal que o disparou e morria com `0xC000013A`
    (Ctrl+Close) quando esse terminal fechava. Teste real: a coleta sobreviveu
    ao fim do shell que a iniciou e terminou com `exit=0`.
35. RAM não é mais confundida com armazenamento: `256GB 8GB RAM`, `512GB 12GB`
    e `8GB de memória` viram `{256}`/`{512}` em `storage_values`. Antes, todo
    anúncio com RAM era rejeitado como “título lista várias capacidades” e o
    produto ficava sem ofertas (ex.: Moto G84 256GB: 0 → 11 matches). Valores
    pequenos (<64GB) ao lado de um 128GB+ também são descartados como RAM.
36. `app/discovery.py`: descoberta de modelos fora do catálogo. A cada 6h (ou
    `REVENDA_DISCOVERY_INTERVAL_MINUTES`), buscas amplas são interpretadas por
    regex conservadoras (iPhone, Galaxy S/A/M, Moto G/Edge, Redmi, Poco, Realme,
    Apple/Galaxy Watch, Amazfit, Garmin, AirPods, Buds, JBL, Sony, QCY, Edifier,
    Beats). Só entra modelo com título sem acessório/peça/avaria, condição
    `new`, preço acima do piso e **2+ vendedores** (ou 4 ofertas em 2 lojas).
    Máx. 2 por rodada e 40 automáticos (`auto-*` no `catalog_key`).
37. Em toda rodada sem alerta enviado, o grupo recebe um **resumo**: produtos,
    ofertas vistas, novas ofertas, suspeitas, modelos descobertos e erros de
    loja (`format_status_message` em `app/telegram.py`).

## 6. Testes

```powershell
python -m pytest -q
# 95 passed
```

Cobrem:

- `test_pricing.py` — parse BRL, total, imposto, desconto, formatação.
- `test_matching.py` — mesmo iPhone, rejeição de Pro/geração/storage/tamanho,
  acessórios, peças, piso de preço, multi-storage, GTIN.
- `test_investigation.py` — usado sem garantia, liquidação, preço extremo sem
  motivo, importado, deep check, cupom.
- `test_alerts.py` — regra abaixo da mediana, sem desconto pequeno, sem mercado,
  mínima histórica, cooldown, envio sem cliente, mensagem.
- `test_market.py` — mediana, deduplicação de agregadores, exclusão de usado,
  mínimo histórico.
- `test_collectors.py` — parsers KaBuM, Carrefour, AliExpress, Buscapé.
- `test_catalog.py` — 31 itens únicos, sincronização idempotente, busca custom.
- `test_db.py` — schema, settings, Telegram sem token, máscara de token.
- `tests/test_review_hardening.py` — condição/usado, disponibilidade, multi-capacidade,
  título colado, ANC, “sem defeito”, anti-SSRF, revalidação do envio e foto/legenda.

## 7. Validação ao vivo

`python -m app.cli doctor`:

- Banco OK, catálogo OK, Telegram OK (token válido, chat ausente).
- KaBuM, Carrefour, AliExpress, Buscapé e Zoom retornando ofertas.
- Mercado Livre aparece como “opcional — sem token”.

Coleta real (duas rodadas, `--no-send`):

- 6 produtos, centenas de ofertas vistas, dezenas compatíveis.
- 0 erros de loja.
- Alertas gerados com explicação, por exemplo:
  - iPhone 14 128GB, R$ 2.829, Amazon via Zoom — mediana R$ 4.449, 36% abaixo,
    risco 30, “motivo do desconto não identificado”.
  - iPhone 15 128GB, R$ 3.799, Amazon via Zoom — mediana R$ 5.499, 31% abaixo,
    risco 30.
  - A mensagem mostra também a faixa mínima–máxima observada, para deixar claro
    quando o mercado tem poucas ofertas (ex.: iPhone 14 com 3 ofertas/2
    vendedores) e a mediana pode estar distorcida.
- Nenhum alerta de usado/vitrine foi enviado como oportunidade.
- Um anúncio de pendrive/capinha chegou a casar antes da correção e agora é
  rejeitado pelo matching.

Dashboard:

```python
from streamlit.testing.v1 import AppTest
at = AppTest.from_file("dashboard/app.py", default_timeout=180)
at.run()
# 0 exceções, 6 abas, 5 métricas, 2 dataframes, 6 botões
```

## 8. Segurança

- `.env` contém o token do bot e está no `.gitignore`.
- `.env.example` não contém segredo.
- `data/` e `*.db` também são ignorados.
- O token nunca deve ser colado em issue, commit ou README.

## 9. Pendências

- [ ] Configurar `chat_id`: enviar `/start` ao bot e rodar
      `python -m app.cli telegram-discover --save`, depois `telegram-test`.
- [ ] Rodar a coleta dos 31 produtos em lotes (`--limit 8`) e revisar os alertas
      reais (quantidade e qualidade).
- [ ] Primeiro commit e push para `https://github.com/guioa/revenda.git`.
      O GitHub CLI não estava autenticado; se o push pedir credencial, usar um
      Personal Access Token ou `gh auth login`.
- [ ] Opcional: Amazon via Playwright; Mercado Livre com OAuth; cotação de frete
      por CEP.

## 10. Comandos de operação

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

# RateMon · лабораторные работы №6 и №7

RateMon — система мониторинга процентной политики банка. GraphQL Gateway принимает клиентские запросы. Пять доменных сервисов обмениваются типизированными protobuf-сообщениями по gRPC, а сервис аутентификации обслуживает REST-контракт. Kafka доставляет бизнес-события. PostgreSQL хранит данные сервисов, Redis обслуживает сессии и кеш запросов рыночных данных.

## Запуск и состояние

Выполните команды запуска в каталоге `iisik-main`.

```powershell
docker compose up --build -d
docker compose ps -a
docker compose logs --tail 50 seed kafka_init
```

Десять постоянно работающих контейнеров должны иметь статус `healthy`. Контейнеры `seed` и `kafka_init` должны завершиться с кодом 0. Первый создаёт недостающие таблицы и загружает демонстрационные данные при пустой БД. Второй создаёт пять топиков событий и соответствующие топики `.dlq`. Используются именованные тома `pgdata` и `kafkadata`. Для штатной остановки используйте `docker compose stop`.

GraphiQL доступен по адресу <http://localhost:8000/graphql>, состояние Gateway — на <http://localhost:8000/health>. Сервис Auth предоставляет Swagger на <http://localhost:8001/docs>. gRPC и Kafka доступны внутри сети Compose.

## GraphQL для защиты

Выполните вход в GraphiQL. Демонстрационный пароль `Demo2026!`. Доступные активные логины `admin`, `analyst`, `rate_manager`, `alco_chair`, `alco_member`, `risk_manager`.

```graphql
mutation {
  login(input: {login: "analyst", password: "Demo2026!"}) {
    accessToken
    user { login role }
  }
}
```

В разделе HTTP Headers укажите `{"Authorization": "Bearer <accessToken>"}`. Выполните сводный запрос, который обращается ко всем сервисам.

```graphql
query Overview {
  me { login role }
  marketIndicators { code latestValue { date value } }
  products { id code benchmark { code } currentRate { rate } rateHistory { effectiveFrom } }
  reportingPeriods { id label status bankMetrics { nim } }
  impactScenarios { id name status }
  monitoringRules { id name currentValue isViolated }
  alertStatistics { total openCritical }
}
```

Для проверки кеша дважды выполните запрос с одной и той же датой. Выберите свободную дату после 17 сентября 2026 года, которая уже наступила. Запишите значение на эту дату и повторите чтение с теми же аргументами. До мутации в логе будет `cache hit`, после неё будет создана новая версия кеша, а запрос вернёт новое значение.

```graphql
query Benchmark($day: Date!) {
  marketIndicator(code: "REFINANCING_RATE") {
    latestValue(onDate: $day) { date value }
  }
}
```

```graphql
mutation RecordBenchmark($day: Date!) {
  recordIndicatorValue(input: {
    indicatorCode: "REFINANCING_RATE", date: $day, value: "9.1234"
  }) { date value }
}
```

Для демонстрации согласования войдите как `rate_manager`. Возьмите `productId` из сводного запроса (например, для `DEP_RET_BYN_6M` на исходных данных), а `periodId` — у закрытого периода `2026-08`. Выберите дату в пределах ближайшего года, позже последней запланированной ставки продукта. Передайте ставку, отличающуюся от текущей в допустимых пределах.

```graphql
mutation Draft($input: CreateRateProposalInput!) {
  createRateProposal(input: $input) { id status }
}
```

Пример переменных. Подставьте актуальную дату и ID продукта.

```json
{
  "input": {
    "productId": "<productId>",
    "proposedRate": "10.500",
    "effectiveFrom": "2026-12-29",
    "justification": "Снижение ставки вслед за рыночной динамикой"
  }
}
```

```graphql
mutation Calculate($input: RunForecastInput!) {
  runForecastAnalysis(input: $input) { id status niiDelta results { metric delta } }
}
```

```json
{
  "input": {
    "name": "Снижение ставки по депозиту",
    "basePeriodId": "<periodId>",
    "horizonMonths": 6,
    "proposalId": "<proposalId>",
    "changes": [{"productId": "<productId>", "newRate": "10.500"}]
  }
}
```

Повторяйте первый запрос до появления `impactScenario.id`, затем отправьте предложение на КУАП. Для утверждения используйте токен `alco_chair`.

```graphql
query CheckScenario($id: ID!) {
  rateProposal(id: $id) { status impactScenario { id status } }
}

mutation Submit($id: ID!) {
  submitRateProposal(proposalId: $id) { id status submittedAt }
}

mutation Approve($id: ID!) {
  decideRateProposal(input: {proposalId: $id, decision: APPROVE, comment: "Утвердить"}) {
    id status decisions { decision decidedAt }
  }
}

query CheckNotifications {
  notifications { id eventType title body }
}
```

Дополнительный сценарий для `analyst`. На исходных данных период `2026-09` открыт. Закрытие рассчитывает показатели банка и запускает проверку правил ЧПМ.

```graphql
mutation ClosePeriod($id: ID!) {
  closeReportingPeriod(periodId: $id) {
    label status bankMetrics { netInterestIncome nim calculatedAt }
  }
}
```

### Маршруты событий

| Действие | Топик Kafka | Результат обработки |
| --- | --- | --- |
| Запись индикатора | `market.indicator-values` | Monitoring обновляет рыночное значение и проверяет спреды |
| Закрытие периода | `finance.period-metrics` | Monitoring проверяет правила ЧПМ |
| Расчёт сценария | `analysis.scenarios` | Rate Policy связывает сценарий с предложением, Monitoring уведомляет автора |
| Отправка на КУАП и решение | `ratepolicy.proposals` | Monitoring уведомляет членов КУАП и автора |
| Утверждение новой ставки | `ratepolicy.rates` | Impact Analysis помечает затронутые прогнозы как `OUTDATED`, Monitoring проверяет правила |

`GET /events?limit=20` возвращает опубликованные события. По `X-Request-ID` ответа GraphQL можно найти запись gRPC-вызова и сохранение события. По `event_id` можно связать записи публикации, обработки и пропуска дубликата.

```powershell
docker compose logs --tail 100 app market_data rate_policy financial_metrics impact_analysis monitoring
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --describe --group monitoring-service
```

## Проверки

Итоговый прогон 29 ноября 2026 года прошёл в Docker Compose. Успешно завершились 62 модульных и локальных сетевых теста, пять сквозных тестов и четыре проверки остановки и восстановления сервисов. После проверок все десять постоянно работающих контейнеров имели статус `healthy`.

```powershell
docker compose run --rm --no-deps app python -m pytest -q
docker compose exec -T -e RATEMON_COMPOSE_TEST=1 app python -m pytest -q tests/test_compose.py
```

Первый запуск проверяет расчёты, роли, GraphQL, реальный gRPC-сокет, дедлайн и повторы, кеш с эмуляцией ошибки Redis и транзакции outbox/inbox. Второй работает с запущенными PostgreSQL, Redis и Kafka, выполняет описанный бизнес-цикл, повторную доставку события с тем же ID и отправку повреждённого события в DLQ. Интеграционный набор добавляет данные в демонстрационную БД, поэтому запускайте его на лабораторном стенде.

Для проверки отказа gRPC один контейнер временно останавливается. Независимый запрос к финансовому сервису продолжает работу, а панель ставок возвращает ставки без спредов.

```powershell
docker compose stop market_data
docker compose exec -T -e RATEMON_OUTAGE_PHASE=market-off app python -m pytest -q tests/test_compose_outages.py -k market_down
docker compose start market_data
docker compose exec -T -e RATEMON_OUTAGE_PHASE=market-on app python -m pytest -q tests/test_compose_outages.py -k market_recovered
```

Для проверки отказа Kafka расчёт сценария сохраняет бизнес-данные и событие в одной транзакции. После запуска брокера тест ожидает подтверждения публикации и уведомления.

```powershell
$marker = [guid]::NewGuid().ToString("N")
docker compose stop kafka
docker compose exec -T -e RATEMON_OUTAGE_PHASE=kafka-off -e "RATEMON_OUTAGE_MARKER=$marker" app python -m pytest -q tests/test_compose_outages.py -k mutation_commits
docker compose start kafka
docker compose exec -T -e RATEMON_OUTAGE_PHASE=kafka-on -e "RATEMON_OUTAGE_MARKER=$marker" app python -m pytest -q tests/test_compose_outages.py -k recovery_delivers
```

## Сверка с методичками

| Раздел | Реализация и проверка |
| --- | --- |
| ЛР6 §1–2 · переход на сетевой обмен | Боевой Gateway и рабочие процессы Compose получают только сетевые клиенты. Локальные адаптеры используются при подготовке исходных данных и в изолированных тестах. |
| ЛР6 §3 · server, client, protobuf request/response | Пять сервисов используют сгенерированные bindings из `contracts/proto`. Сохранены пакеты, существующие RPC и номера полей ЛР2. Появились дополнительные поля и RPC для операций, которые уже использовал Gateway. Проверяется вызовом сгенерированного stub и GraphQL-запросами. |
| ЛР6 §4 · Kafka producer, consumer и payload | Outbox отправляет UTF-8 JSON с версией 1 по существующим контрактам из `contracts/events`. Потребители выполняют операции с предложениями, сценариями, правилами и уведомлениями. Проверяются все шесть типов событий. |
| ЛР6 §5–7 · единый сценарий и роли слоёв | Согласование ставки проходит через Gateway, Rate Policy, Impact Analysis, Financial Metrics, Market Data и Monitoring. Доменные проверки и вычисления выполняет сервисный слой. |
| ЛР7 §1–2, §4 · частичные сбои и обработка ошибок | Сетевые статусы переводятся в доменные ошибки GraphQL. После сбоя брокера outbox продолжает публикацию. Ошибка обработчика откатывает бизнес-изменения и запись inbox вместе. |
| ЛР7 §3 · timeout и retry | Дедлайн попытки задаёт `GRPC_TIMEOUT` (по умолчанию 5 с). Вложенные RPC ограничены оставшимся временем. Только чтения повторяются при `UNAVAILABLE` и `DEADLINE_EXCEEDED`, максимум три попытки с паузами 0,2 и 0,4 с. После транспортного сбоя клиент переоткрывает канал для повторного разрешения адреса сервиса. |
| ЛР7 §4, §8 · ошибки Kafka и дубликаты | Kafka подтверждает запись перед пометкой outbox. Потребитель подтверждает offset после транзакции inbox и обработчика или подтверждённой записи в DLQ. После трёх неудачных попыток сообщение помещается в `.dlq` соответствующего топика. Inbox защищает бизнес-эффект по паре группа и ID события. |
| ЛР7 §5 · Redis | Кешируются справочник, последние значения, интервалы и статистика индикаторов. Redis хранит protobuf-ответы 60 с. Запись значения меняет ревизию индикатора в той же транзакции PostgreSQL, поэтому старые ключи перестают участвовать в чтении и истекают по TTL. При ошибке Redis запрос читает PostgreSQL. |
| ЛР7 §6 · логирование | В логах есть сервис, метод, статус и номер попытки, `request_id` GraphQL, `event_id`, топик, раздел, offset, потребитель, кеш и DLQ. |
| ЛР7 §7–9 · стабилизация | Проверки покрывают штатные бизнес-операции, деградацию при потере Market Data, работу в отсутствие Kafka и доставку накопленного события после восстановления. |

За пределами Compose сгенерируйте Python-модули командами `python -m pip install -r requirements.txt` и `python scripts/generate_proto.py`. Для запуска Gateway нужны реальные сервисы по адресам `<SERVICE>_GRPC` и `AUTH_URL`. Для gRPC применяется служебный токен `SERVICE_TOKEN`. В Compose значения `GRPC_TIMEOUT`, `SERVICE_TOKEN` и `JWT_SECRET` можно задать через `.env`.

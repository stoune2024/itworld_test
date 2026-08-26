# ITWorld — тестовое задание Middle Backend Developer

Реализация ядра платёжной платформы на **Python 3.11 + Django 5.2 + PostgreSQL**. HTTP-слой намеренно реализован на обычных Django `View`/`JsonResponse`; **Django REST Framework не используется**.

## Что реализовано

- Merchant / Project / Invoice / Payment / LedgerEntry / ExchangeRate / NotificationDelivery.
- Денежные значения только через `Decimal`, хранение с фиксированной точностью.
- DB-level `UniqueConstraint`, `CheckConstraint`, индексы под реальные запросы.
- Баланс merchant вычисляется из ledger, отдельного mutable balance-поля нет.
- Явный state machine для Invoice.
- Идемпотентное создание invoice по `project + merchant_invoice_id`.
- Идемпотентный payment callback по глобальному `transaction_id`.
- Атомарная обработка callback через `transaction.atomic()` + `select_for_update()` на invoice.
- Сохранение FX-rate и рассчитанной суммы на момент платежа.
- Комиссия — отдельная debit-проводка в ledger.
- Batch management-команда для истечения счетов.
- Merchant report без N+1: один параметризованный SQL-запрос с предварительной агрегацией платежей и комиссии.
- HMAC-подписанные webhook delivery records, retry/backoff и idempotency key.
- Бонус: отдельный FastAPI rates-service с кэшированием и HTTP-таймаутом.
- pytest-тесты бизнес-логики и отдельный тест конкурентного доступа на PostgreSQL.
- Ruff.

## Архитектура

```text
billing/
├── auth.py           # API key / internal token authentication
├── domain.py         # правила домена, money helpers, Invoice state machine
├── models.py         # persistence model + DB constraints/indexes
├── repositories.py   # повторно используемые read-side queries
├── rates.py          # порт RateProvider + HTTP adapter
├── reporting.py      # агрегированный merchant report
├── schemas.py        # входные DTO/validation через Pydantic
├── services.py       # application/business orchestration
├── views.py          # тонкий HTTP adapter, без бизнес-логики
└── management/
    └── commands/
        ├── expire_invoices.py
        ├── deliver_notifications.py
        └── bootstrap_demo.py
rates_service/
└── main.py           # FastAPI bonus service
```

Основная граница слоёв: **View → Service → Model/Repository/External Adapter**. View занимается только HTTP: auth, decode/encode JSON и mapping ошибок. Состояния и транзакционные инварианты находятся в service/domain слоях. Доступ к FX-сервису изолирован интерфейсом `RateProvider`, поэтому в тестах его легко заменить на fake.

### Почему не Repository/UoW «ради паттерна»

Repository добавлен только там, где он даёт повторно используемую read-side абстракцию. Для write-side Django `transaction.atomic()` и `select_for_update()` уже дают понятную Unit of Work семантику, поэтому отдельный UoW-класс не добавлялся: это KISS и меньше косвенности.

## State machine Invoice

Терминальные статусы: `paid`, `overpaid`, `expired`, `cancelled`.

Разрешённые переходы:

| From | To |
|---|---|
| `new` | `pending`, `underpaid`, `paid`, `overpaid`, `cancelled`, `expired` |
| `pending` | `paid`, `underpaid`, `overpaid`, `cancelled`, `expired` |
| `underpaid` | `underpaid`, `paid`, `overpaid`, `cancelled`, `expired` |
| `paid` | — |
| `overpaid` | — |
| `expired` | — |
| `cancelled` | — |

`pending` оставлен как явное состояние жизненного цикла, хотя текущая бизнес-операция создания счёта его не требует. Это позволяет добавить отдельный payment-processing шаг без изменения enum.

## Обработка платежа

1. Invoice блокируется через `SELECT ... FOR UPDATE`.
2. Проверяется, не пришёл ли уже `transaction_id`.
3. FX rate запрашивается у отдельного rates-service.
4. В `Payment` сохраняется исходная сумма/валюта, rate и converted amount.
5. Рассчитывается cumulative converted amount по invoice.
6. State machine определяет новый статус.
7. Создаётся ledger credit на всю фактически полученную сумму.
8. При переходе в `paid`/`overpaid` создаётся отдельный ledger debit комиссии.
9. Для terminal status в той же транзакции создаётся `NotificationDelivery`.

Такой порядок важен: webhook-запись появляется только вместе с успешно закоммиченным изменением состояния. Если транзакция откатится, потерянного webhook нет — но и ложного webhook нет.

### Границы overpaid

`overpaid`, когда накопленная converted-сумма строго больше `invoice.amount * 1.01`.

Переплата до и включая 1% считается успешно оплаченным invoice (`paid`), потому что ТЗ задаёт порог только для большого overpayment.

## Комиссия

`max(invoice_amount * 1%, 0.50)` в валюте invoice.

Комиссия не вычитается из payment и не «зашивается» в balance. Она отдельной debit-проводкой видна в ledger и попадает в отчёт.

## Баланс

Баланс merchant не хранится как поле.

```text
balance(currency) = Σ CREDIT(amount) - Σ DEBIT(amount)
```

Именно ledger является единственным источником истины. Это исключает класс рассинхронизаций вида «баланс обновили, а ledger забыли обновить».

## Аутентификация

Публичные API используют `X-Api-Key` проекта. В БД хранится не сам секрет, а HMAC-SHA256 digest с `API_KEY_PEPPER`.

Internal callback использует отдельный `X-Internal-Token` и **не принимает `X-Api-Key`**.

Webhook merchant подписывается `HMAC-SHA256(callback_secret, canonical_json_payload)` и отправляется с заголовками:

- `X-Signature`
- `X-Idempotency-Key`

## Идемпотентность и гонки

### Создание invoice

DB unique constraint на `(project_id, merchant_invoice_id)` + `select_for_update` делают повторный запрос безопасным. Повтор возвращает уже созданную запись.

### Payment callback

`Payment.transaction_id` — глобально уникален. Для одного invoice все callbacks сериализуются lock'ом invoice. Для race по одному transaction id между разными invoice дополнительно используется уникальное ограничение и обработка `IntegrityError`.

### Два callback одновременно

Если приходят `tx-a` и `tx-b` одновременно для одного invoice, один transaction получает lock первым, второй ожидает. После первого commit второй увидит актуальное состояние и посчитает cumulative total на свежих данных. Нельзя получить два fee-entry: на `(payment, entry_type)` стоит unique constraint, а fee дополнительно проверяется в транзакции.

## Просрочка

`python manage.py expire_invoices --batch-size 1000`

Команда обрабатывает только `new/pending/underpaid` invoices с истёкшим `expires_at`, чанками по 1000. Повторный запуск идемпотентен.

## Уведомления

`NotificationDelivery` хранится в БД до отправки, поэтому commit бизнес-операции не зависит от доступности merchant URL.

Worker:

```bash
python manage.py deliver_notifications
```

Используется `select_for_update(skip_locked=True)`, чтобы несколько worker-инстансов не взяли одну запись одновременно. Retry имеет exponential backoff.

Строго **exactly-once delivery через внешний HTTP невозможно гарантировать**: если merchant получил запрос, а наш процесс упал до сохранения `sent`, запись уйдёт повторно. Поэтому реализация сознательно использует **at-least-once + idempotency key**. Получатель должен дедуплицировать `X-Idempotency-Key`. Это честнее и надёжнее, чем делать вид, что exactly-once существует на границе двух систем.

## Отчёт

`GET /api/v1/merchants/{id}/report/?date_from=&date_to=&group_by=day|project`

В запросе платежи и комиссии сначала агрегируются до одной строки на invoice, и только после этого присоединяются к invoices. Это предотвращает классическую ошибку fan-out:

```text
invoice 1 × payment 1 × fee 1
invoice 1 × payment 2 × fee 1
```

из-за которой `SUM(invoice.amount)` и `SUM(fee)` начинают завышаться.

Основные индексы:

- `billing_invoice(project_id, issued_at)` — отбор invoice для report;
- `billing_project(merchant_id)` — ограничение по merchant;
- `billing_payment(invoice_id)` — агрегация поступлений;
- `billing_ledgerentry(invoice_id, entry_type)` — агрегация комиссии.

Запрос собран в `billing.reporting.merchant_report()`.

Для проверки плана в поднятом PostgreSQL:

```sql
EXPLAIN (ANALYZE, BUFFERS)
-- вставить SQL из billing.reporting.merchant_report()
```

В этой среде PostgreSQL/Docker недоступны, поэтому **фактический план выполнения здесь не подменяется выдуманным выводом**. SQL и индексы приложены таким образом, чтобы reviewer мог получить реальный `EXPLAIN` одной командой в Docker-среде.

## API

### Создать invoice

```bash
curl -X POST http://localhost:8000/api/v1/invoices/ \
  -H 'Content-Type: application/json' \
  -H 'X-Api-Key: <project-api-key>' \
  -d '{
    "merchant_invoice_id": "order-1001",
    "amount": "100.00",
    "currency": "USD",
    "expires_at": "2027-01-01T12:00:00Z"
  }'
```

### Payment callback

```bash
curl -X POST http://localhost:8000/internal/payments/ \
  -H 'Content-Type: application/json' \
  -H 'X-Internal-Token: <internal-token>' \
  -d '{
    "invoice_id": "<invoice-id>",
    "transaction_id": "provider-tx-42",
    "amount": "50.00",
    "currency": "USD",
    "received_at": "2026-08-26T16:30:00Z"
  }'
```

## Формат ошибки

```json
{
  "error": {
    "code": "validation_error",
    "message": "Некорректные входные данные",
    "details": []
  }
}
```

HTTP-коды: `401` auth, `404` resource not found, `409` conflict/domain transition, `422` validation, `5xx` — только инфраструктурные/неожиданные ошибки.

## Запуск

```bash
cp .env.example .env
docker compose up --build
```

Миграции выполняются автоматически при старте `web`.

Получить демо credentials:

```bash
docker compose exec web python manage.py bootstrap_demo
```

## Тесты

```bash
docker compose run --rm web pytest
```

Тестовый набор покрывает:

- exact payment;
- minimum fee;
- underpaid → paid;
- overpaid > 1%;
- полное зачисление переплаты;
- duplicate transaction;
- FX conversion snapshot;
- terminal transition protection;
- конкурентные callbacks для одного invoice.

## Линтинг

```bash
ruff check .
```

## Допущения

1. **Валюты.** Для тестового проекта используется whitelist `USD/EUR/GBP/RUB/CNY`. Перед production это лучше вынести в отдельный справочник или ISO-4217-адаптер.
2. **Точность FX.** Rate хранится до 8 знаков после запятой, итоговая money-сумма — до 2 знаков. Конвертация округляется `ROUND_HALF_UP`.
3. **Источник FX.** Бонусный сервис в репозитории использует демонстрационный каталог в памяти. Архитектурно Django не знает, откуда пришёл курс: он зависит только от `RateProvider`.
4. **Публичный доступ к merchant balance/report.** Любой активный project merchant-а может читать balance/report своего merchant-а. Проект другого merchant-а получить нельзя.
5. **Дата отчёта.** Фильтр применяется к `Invoice.issued_at`, верхняя граница `date_to` исключающая (`[date_from, date_to)`). Payments/fees относятся к выбранным invoice целиком.
6. **Overpaid threshold.** `> 1%` → `overpaid`, `<= 1%` → `paid`.
7. **Payment после expiry.** Автоматический expiry выполняется management-командой. До момента её запуска callback ещё может быть обработан; это типичное ожидаемое поведение для фонового расписания. В более строгом production-варианте дополнительной проверкой отклонял бы платежи, пришедшие после `expires_at`.
8. **Exactly-once webhook.** Невозможно гарантировать на внешней HTTP-границе; выбран at-least-once + consumer-side idempotency key.
9. **Callback HTTP status.** Любой 2xx считается успешной доставкой.
10. **Ротация API-ключа.** В задании не требуется. Перед production добавил бы версионирование ключей и период перекрытия при ротации.

## Что бы я добавил перед production

- Настоящий provider adapter для FX вместо demo catalog.
- Отдельный outbox/event table, если понадобится больше типов domain events.
- Фоновый scheduler/worker вместо ручного запуска management-команд.
- Observability: structured logs, metrics, tracing, alerting.
- Secret storage / KMS и key rotation.
- Ограничение частоты запросов и размера тела запроса.
- Интеграционный pipeline для PostgreSQL и CI.

## Проверка в текущей среде

Структура, миграции, тесты и конфигурация подготовлены. В текущей рабочей среде отсутствуют Docker daemon, PostgreSQL и сетевой доступ к PyPI, поэтому зависимости не удалось установить и фактический `pytest`/`manage.py migrate` здесь не запускался. Чтобы не создавать ложное впечатление, это явно зафиксировано; проект рассчитан на проверку командой `docker compose up --build`.

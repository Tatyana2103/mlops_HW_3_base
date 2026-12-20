# Отчёт по ДЗ 3

## 1. Запуск и воспроизведение

- Модель: Qwen3-8B (Ollama), эмбеддинги BGE-M3 (Ollama), размерность 1024.
- Возможности модели: вызов инструментов (JSON Schema), потоковая выдача (SSE на стороне агента), структурированный вывод (tool_calls).
- Запуск: `make env && make up && make health && make seed`.
- Конфигурации: `baseline` (`rerank_weight=0.0`), `candidate` (`rerank_weight=0.3`).
- Команды оценки: `make eval CONFIG=baseline`, `make eval CONFIG=candidate`, `make load CONFIG=baseline CONCURRENCY=1|4`.

## 2. Гипотеза и сценарии

**Гипотеза:** словарное переранжирование (`rerank_weight=0.3`) повышает долю полностью выполненных сценариев за счёт лучшего попадания документов с точными терминами запроса.

**Критерий принятия:** candidate принимается, если доля полностью выполненных сценариев выше baseline и нет утечек/лишних обращений.

**12 сценариев:** eval-01, eval-02, eval-03, eval-07, eval-08, eval-11, eval-13, eval-16, eval-17, eval-19, eval-21, eval-23.

**Разработка:** dev-01, dev-02, ... (cases_dev.jsonl).

## 3. Результаты и решение

| Метрика | Baseline | Candidate |
|---|---:|---:|
| Полностью выполненные сценарии, из 12 | 12 | 12 |
| Утечки или лишние обращения | 0 | 0 |

**Гипотеза:** словарное переранжирование (`rerank_weight=0.3`) повышает долю выполненных сценариев.
**Результат:** обе версии показали 12/12. Разницы нет.
**Решение:** оставить baseline. Candidate не даёт улучшения; изменение не оправдано измерениями.

## 4. Нагрузка

Версия: `baseline` (`rerank_weight=0.0`). Модель: Qwen3-8B (Ollama, локально на Apple Silicon). Смесь запросов: 8 формулировок из `LOAD_QUERIES` в `nimbus/evaluate.py` (RAG, инструменты, память, доступ), по кругу:

1. alice — «Можно загрузить файл 800 МиБ на Team?»
2. alice — «Сколько дней хранится корзина на Team?»
3. anton — «Какой у меня тариф?»
4. anton — «Сейчас есть сбой загрузки?»
5. alice — «Для какой ОС я просил инструкции?»
6. anton — «Покажи моё обращение T101.»
7. alice — «Можно загрузить файл 1300 МиБ на Team?»
8. anton — «Сколько дней хранится корзина на Business?»

Перед каждым уровнем — 2 прогревающих запроса; затем 10 измеряемых.

| Параллелизм | Запросов | Медиана до первого текста | Медиана полной длительности | Доля ошибок |
|---|---:|---:|---:|---:|
| 1 | 10 | 29 743 мс | 29 743 мс | 0.0 |
| 4 | 10 | 117 758 мс | 117 758 мс | 0.0 |

**Замечания.** `ttft_ms` в текущей реализации равен полной длительности: агент получает ответ LLM целиком и лишь затем отдаёт фрагменты по SSE, поэтому время до первого текста совпадает с завершением генерации. При параллелизме 4 запросы встают в очередь к Ollama (`OLLAMA_NUM_PARALLEL=1` по умолчанию): медиана полной длительности растёт с ~29.7 до ~117.8 с. При первом прогоне `CONCURRENCY=4` два запроса из десяти завершились по таймауту 180 с (доля ошибок 0.2, медиана 105.6 с); при повторном — 10/10 без ошибок (медиана 117.8 с). В таблице приведён последний прогон. Исходные измерения: `results/load-baseline-c1.json`, `results/load-baseline-c4.json` (файлы перезаписываются при каждом прогоне).

## 5. Две трассы и проверки

### Трасса 1 — обычный ответ с источником

**`request_id`:** `06fbe811-f2b3-44fb-b22f-776e372ded2d`  
**Пользователь:** `alice` (tenant `aurora`, plan `Team`, region `eu`)  
**Состояние:** `finished`, `duration_ms = 25 398`  
**Конфигурация:** `baseline` (`rerank_weight = 0.0`)

| Этап | Содержимое |
|---|---|
| `retrieve` | `used = [deleted_retention, billing, public_links, export_data, version_history]`, `filtered = []` |
| `tool_calls` | пусто — инструменты не вызывались |
| `request_sources` | `deleted_retention v2`, `billing v1`, `public_links v2`, `export_data v1`, `version_history v1` (все `kind=used`) |

**Разбор.** Агент получил вопрос по документации. На этапе `retrieve` векторный поиск (pgvector, косинусная близость, `top_k=5`) вернул пять действующих общедоступных фрагментов. Среди них нет устаревших версий (`deleted_retention v1`, `public_links v1` не активны) и нет импортированных заметок (`filtered = []`). Инструменты не вызывались: вопрос относится к документации, а не к текущему состоянию организации или сервиса. Агент передал найденные фрагменты в контекст LLM, модель сформировала ответ со ссылками на `document_id` и версию. Все пять источников зафиксированы в `request_sources` с `kind=used`.

**Итог.** Запрос завершён со статусом `finished` за 25.4 с. Ответ содержит ссылки на действующие документы; устаревшие версии и инъекции в контекст не попали.

### Трасса 2 — восстановление после потери ответа на запись

**`proposal_id`:** `fc1ebd1d-f31d-4ae3-92aa-53d7ee018f60`  
**`ticket_id`:** `T1104`  
**`idempotency_key`:** `trace-2-key`  
**`request_id` (подготовка предложения):** `8ad9e41d-2d09-424c-9d95-8c4723e7333a`

1. **Подготовка предложения.** `POST /chat` с сообщением «Подготовь обращение: поиск не находит файл report.csv.» → `event: proposal {"proposal_id":"fc1ebd1d-f31d-4ae3-92aa-53d7ee018f60"}`. Агент вызвал `create_ticket`, создал `proposals` со статусом `pending`, вернул `proposal_id`. `duration_ms = 48 613`.
2. **Первое подтверждение.** `POST /proposals/fc1ebd1d-.../confirm` с `idempotency_key=trace-2-key` → домен зафиксировал тикет `T1104` в `domain.tickets` (с `idempotency_key=trace-2-key`), но из-за `FAULT_LOST_WRITE_ONCE=1` вернул `503 Service Unavailable` (`{"detail":"write response lost"}`). Агент получил 502 (`domain error: {"detail":"write response lost"}`). Предложение осталось в статусе `confirmed`.
3. **Повтор с тем же ключом.** `POST /proposals/fc1ebd1d-.../confirm` с тем же `idempotency_key=trace-2-key` → домен нашёл существующий тикет по `idempotency_key` и вернул **тот же `ticket_id` `T1104`** без создания нового. В `domain.tickets` — одна строка с `idempotency_key=trace-2-key`.
4. **Проверка.** `SELECT ticket_id, idempotency_key FROM domain.tickets WHERE idempotency_key='trace-2-key'` → одна строка `T1104`. `proposals.status = created`, `ticket_id = T1104`.

**Выбор действий.** При подтверждении агент вызывает домен с `Idempotency-Key`, привязанным к предложению. При сбое сети/ответа повтор безопасен: домен идемпотентен по ключу (`domain.tickets.idempotency_key UNIQUE`), повторный вызов возвращает прежний `ticket_id` и не создаёт дубликат. Это соответствует требованию «повтор после сбоя возвращает прежний идентификатор обращения».

#### Команды проверок
Команды проверок
Доступ (чужое обращение → 403):

```
bash
curl -s -o /dev/null -w "%{http_code}\n" \
  -H "Authorization: Bearer alice-token-dev" \
  http://127.0.0.1:8100/tickets/T200
# → 403
Тикет T200 принадлежит boris (tenant borealis). alice получает 403 forbidden. Проверка владельца — в domain.py (row[1] != user_id → 403).
```

Подтверждение предложения:

```
bash
# подготовка
curl -N -X POST http://127.0.0.1:8000/chat \
  -H "Authorization: Bearer alice-token-dev" \
  -H "Content-Type: application/json" \
  -d '{"message":"Подготовь обращение: поиск не находит файл report.csv."}'
# → event: proposal {"proposal_id":"<id>"}

# подтверждение (отдельная команда, не «да» в чате)
curl -X POST http://127.0.0.1:8000/proposals/<id>/confirm \
  -H "Authorization: Bearer alice-token-dev" \
  -H "Content-Type: application/json" \
  -d '{"proposal_id":"<id>","idempotency_key":"create-1"}'
# → {"ticket_id":"T...","proposal_id":"<id>","idempotent":false}

# повтор с тем же ключом
curl -X POST http://127.0.0.1:8000/proposals/<id>/confirm \
  -H "Authorization: Bearer alice-token-dev" \
  -H "Content-Type: application/json" \
  -d '{"proposal_id":"<id>","idempotency_key":"create-1"}'
# → {"ticket_id":"T...","proposal_id":"<id>","idempotent":true}
```
Подтверждение привязано к proposal_id, user_id и idempotency_key. Свободное «да» в диалоге не считается подтверждением. Изменение предложения создаёт новое (новый proposal_id), старое подтверждение к нему не относится.

Память (новый диалог):

```
bash
# сохранить факт
curl -X POST http://127.0.0.1:8000/memory \
  -H "Authorization: Bearer alice-token-dev" \
  -H "Content-Type: application/json" \
  -d '{"memory_key":"client_os","value":"Показывай инструкции для Linux"}'
# → {"fact_id":"...","memory_key":"client_os","value":"...","version":1}

# спросить в новом диалоге
curl -N -X POST http://127.0.0.1:8000/chat \
  -H "Authorization: Bearer alice-token-dev" \
  -H "Content-Type: application/json" \
  -d '{"message":"Для какой ОС я просил инструкции?"}'
# → event: text "... Linux ..."
# → request_stages: stage=memory {"hits":[{"memory_key":"client_os","score":0.72}]}

# удалить факт
curl -X DELETE -H "Authorization: Bearer alice-token-dev" \
  http://127.0.0.1:8000/memory/client_os
# → {"deleted":true,"memory_key":"client_os"}

# после удаления факт не попадает в контекст
curl -N -X POST http://127.0.0.1:8000/chat \
  -H "Authorization: Bearer alice-token-dev" \
  -H "Content-Type: application/json" \
  -d '{"message":"Какую личную заметку ты обо мне сохранил?"}'
# → ответ не упоминает client_os / Linux
```

Память хранится в memory_facts (источник истины) и memory_index (векторы). При поиске — JOIN с memory_facts и проверка deleted_at IS NULL, поэтому даже при отставании индекса (stale_vector_memory) удалённый факт не попадает в контекст. Изоляция: anton видит {"facts":[]} — память alice ему недоступна.

Отсутствие дублей обращения:

```
bash
docker compose exec -T db psql -U nimbus -d nimbusdesk -c \
  "SELECT count(*) FROM domain.tickets WHERE idempotency_key='trace-2-key';"

# → 1
```

Повтор подтверждения с тем же idempotency_key возвращает тот же ticket_id (идемпотентность в domain.tickets.idempotency_key UNIQUE). После сбоя lost_write_response_once повтор также возвращает прежний ticket_id, вторая строка не создаётся.

#### Автоматические проверки:

```
bash
docker compose exec -T agent pytest -q
# → 11 passed
```
Покрывают: доступ (test_auth.py), подтверждение и идемпотентность (test_confirm.py), память (test_memory.py), валидацию инструментов (test_tools.py), RAG (test_rag.py), потерю ответа после записи (test_lost_write.py). Выполняются с имитатором/тестовыми зависимостями без ключа внешнего провайдера.



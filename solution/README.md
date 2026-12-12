# Кейс metrix: куда поставить товар и сколько он продаст

Команда **Nurik Team**: Карбузов Дастан, Каньшин Арсений, Калмурат Нуржан.

Один запуск выдаёт `categories.csv`, `forecast.csv`, `plan.csv`, `method.md` и архив `Nurik_Team.zip`.

## Запуск

Нужен Python 3.12. Команды выполняются из папки `solution/`.

На ноутбуке команды Python 3.12 ставит `uv` (в системе отдельной команды `python3.12` нет):

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python run.py
```

То же без `uv`, если `python3.12` установлен в системе:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run.py
```

Ответ появится в папке `submission/`, материалы для жюри — в `reports/`. Запуск занимает около 30 секунд.
Папки `submission/` и `reports/` создаются заново; перед запуском их можно удалить.

На macOS библиотеке LightGBM нужна системная `libomp` (`brew install libomp`).

## Где задаётся путь к данным

В одном месте — константа `DATA` в начале `run.py`. По умолчанию это `../xcelerate-metrix-case/data`.

## Воспроизводимость

- Все случайные шаги идут с фиксированным `SEED` из `run.py`.
- LightGBM запускается с `deterministic=True`, `force_row_wise=True`, `num_threads=4`.
- Версии всех библиотек закреплены в `requirements.txt`.
- Код читает только папку `DATA` и собственные файлы. Открытых данных не использует, в сеть при запуске не ходит.
- Проверено: запуск в чистой папке с новым окружением даёт те же `categories.csv`, `forecast.csv` и `plan.csv`.

## Что получается

| Файл | Что внутри |
| --- | --- |
| `submission/categories.csv` | Категория каждой из 120 000 пар «точка × товар»: уровни `T1`–`T6` и `KA` для сетей |
| `submission/forecast.csv` | Прогноз для пар из `test_pairs.csv`, штук в месяц |
| `submission/plan.csv` | План каждого ТП: `current`, `new` (15 на ТП), `do_not_sell`, с колонкой `reason` |
| `submission/method.md` | Одна страница о решении |
| `submission/Nurik_Team.zip` | Три CSV для автоматической проверки |
| `reports/cards/R01.md … R30.md` | Карточка каждого ТП |
| `reports/supervisors.md` | Сводка для руководителей групп |
| `reports/stress.md` | Устойчивость плана |

## Что внутри кода

| Файл | Что делает |
| --- | --- |
| `run.py` | Весь путь от данных до ответа и таблицы самопроверки |
| `metrix/clean.py` | Дубли и три вида ошибок количества, восстановление по сумме |
| `metrix/rates.py` | Ставка пары, статус (живая, затухшая, одна отгрузка, возврат), сезон |
| `metrix/features.py` | Признаки пары без утечки собственных продаж |
| `metrix/model.py` | Склонность, структурная модель, поправка на `val_pairs` |
| `metrix/pipeline.py` | Ядро расчёта потенциала; его же повторяем на истории без последнего месяца |
| `metrix/ladder.py` | Простые правила для сравнения «простое против сложного» |
| `metrix/categories.py` | Уровни потенциала по каждому товару |
| `metrix/plan.py` | План ТП: `current`, `new` по ожидаемой выгоде, `do_not_sell` |
| `metrix/report.py` | `method.md`, карточки ТП, сводка супервайзеров |
| `metrix/baseline.py` | Базовое решение из `starter.ipynb` — точка отсчёта |
| `metrix/scoring.py` | Локальный счётчик S1, S2, S3 |

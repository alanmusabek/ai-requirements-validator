# Отчёты о проверке документа кейса

Все файлы в этой папке сформированы агентом `reqcheck` автоматически в результате прогонов и не
редактировались вручную. HTML-версии отрисованы из JSON встроенным рендером агента
(`reqcheck.report.render_html`) без обращения к модели.

## Основной отчёт — по выданному документу `requirements.md`

| Файл | Что это |
| :--- | :--- |
| [requirements-report.md](requirements-report.md) | Отчёт (Markdown) |
| [requirements-report.json](requirements-report.json) | Те же данные в машиночитаемом виде |
| [requirements-report.html](requirements-report.html) | HTML-версия отчёта |

- Документ: `examples/requirements.md` — копия `docs/requirements.md` из репозитория кейса
  (BCC-HUB/ai-requirements-validator-task); номера строк в отчёте совпадают с исходным файлом.
- Контрольная сумма в паспорте отчёта (SHA-256 `8c2b35d617f1629b…`) посчитана по рабочей копии файла
  на Windows, где git хранит его с окончаниями строк CRLF. Оригинал кейса и файл в этом репозитории
  используют окончания LF, их SHA-256 — `e7dae55e5453a250…`. Текст документа идентичен: копии
  различаются только окончаниями строк, поэтому номера строк и цитаты в отчёте совпадают с оригиналом.
  Агент приводит окончания строк к единому виду до анализа, поэтому на результат проверки это не влияет.
- Версия агента: тег `v1.0.1`.
- Команда:

```powershell
reqcheck examples/requirements.md reports/requirements-report.md --model gemini-3.8-flash
```

- Модели: настроена `gemini-3.8-flash`. В момент прогона `gemini-3.8-flash` и `gemini-3.7-flash` были
  перегружены у Google (ответ 503), поэтому агент перешёл по цепочке резервных моделей; ответы дали
  `gemini-3.6-flash` (2 запроса) и `gemini-3.5-flash-lite` (12 запросов) — это указано в паспорте отчёта.
  Резервные модели для этого прогона: `GEMINI_FALLBACK_MODELS=gemini-3.7-flash,gemini-3.6-flash,gemini-3.5-flash-lite`.
- Качество по эталонной разметке ([eval/golden/requirements.golden.yaml](../eval/golden/requirements.golden.yaml)):
  найдены все 6 критичных эталонных дефектов; нарезка покрывает все 20 обязательных мест;
  все 57 цитат найдены в тексте документа.

## Дополнительно — тот же документ в формате PDF

[from-pdf/](from-pdf/) — отчёт по `examples/requirements.pdf` (PDF, собранный из того же `requirements.md`,
вход по ТЗ — PDF), версия `v1.0.0`, модель `gemini-3.5-flash-lite`:

```powershell
reqcheck examples/requirements.pdf reports/from-pdf/requirements-report.md --model gemini-3.5-flash-lite
```

## Оценка по эталону

```powershell
python eval\run_eval.py reports\requirements-report.json --doc examples\requirements.md
python eval\run_eval.py reports\from-pdf\requirements-report.json --doc examples\requirements.pdf
```

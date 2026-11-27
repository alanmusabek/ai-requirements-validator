# Отчёт о проверке документа кейса

Файлы в этой папке сформированы агентом `reqcheck` автоматически в результате прогона и не
редактировались вручную:

| Файл | Что это |
| :--- | :--- |
| [requirements-report.md](requirements-report.md) | Отчёт (Markdown) — сформирован агентом |
| [requirements-report.json](requirements-report.json) | Те же данные в машиночитаемом виде — сформированы агентом |
| [requirements-report.html](requirements-report.html) | HTML-версия того же отчёта, отрисованная из JSON встроенным рендером агента (`reqcheck.report.render_html`), без обращения к модели |

## Параметры прогона

- Документ: `requirements.pdf` из репозитория кейса (BCC-HUB/ai-requirements-validator-task),
  SHA-256 `a5b253e5bb4cd85af98febc8fc8cc6cbee58998f9a19d498c44e149270903330`.
- Версия агента: тег `v1.0.0`.
- Модель: `gemini-3.5-flash-lite` (бесплатный тариф Google AI Studio), 16 запросов, около 4 минут.
- Команда:

```powershell
reqcheck requirements.pdf reports\requirements-report.md --model gemini-3.5-flash-lite
```

Модель по умолчанию — `gemini-3.8-flash`. В вечер прогона она и `gemini-3.7-flash` были перегружены
у Google (ответ 503), а затем исчерпали дневную квоту бесплатного тарифа, поэтому отчёт сформирован
моделью `gemini-3.5-flash-lite` — она указана в паспорте отчёта.

## Качество

По эталонной экспертной разметке ([eval/golden/requirements.golden.yaml](../eval/golden/requirements.golden.yaml),
50 дефектов): найдено около 80% эталонных дефектов, все 6 критичных, все 6 помечены как критичные;
нарезка покрывает все 20 обязательных мест, все 64 цитаты найдены в тексте документа.

```powershell
python eval\run_eval.py reports\requirements-report.json --doc examples\requirements.pdf
```

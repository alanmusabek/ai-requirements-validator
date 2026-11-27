Документ «{{ doc_name }}» (номер строки | текст):
<document>
{{ text }}
</document>

Все требования, выделенные из документа (ID отчёта — ID в документе — тип — строки — краткая формулировка):
{% for r in all_reqs %}
- {{ r.rid }} — {{ r.source_id or "—" }} — {{ r.type }} — {{ r.lines }} — {{ r.summary }}
{% endfor %}

Проверь требования этого пакета:
{% for r in batch %}

### {{ r.rid }}{% if r.source_id %} ({{ r.source_id }}){% endif %}, тип {{ r.type }}, раздел «{{ r.section }}», строки {{ r.lines }}
Цитата: «{{ r.quote }}»
{% if r.lint %}
Подсказки лексической проверки:
{% for h in r.lint %}
- «{{ h.term }}» — {{ h.category }}: {{ h.hint }}
{% endfor %}
{% endif %}
{% endfor %}

Верни results — по одному элементу на каждое требование пакета ({{ batch | map(attribute="rid") | join(", ") }}), в том же порядке.

Документ «{{ doc_name }}» (номер строки | текст):
<document>
{{ text }}
</document>

Все требования, выделенные из документа (ID отчёта — ID в документе — строки — краткая формулировка):
{% for r in all_reqs %}
- {{ r.rid }} — {{ r.source_id or "—" }} — {{ r.lines }} — {{ r.summary }}
{% endfor %}

Найди двусмысленности и непроверяемые формулировки в требованиях пакета:
{% for r in batch %}
- {{ r.rid }}{% if r.source_id %} ({{ r.source_id }}){% endif %}, строки {{ r.lines }}: «{{ r.quote }}»
{% endfor %}

Верни findings (rid — ID требования из пакета). Если двусмысленностей нет — пустой список.

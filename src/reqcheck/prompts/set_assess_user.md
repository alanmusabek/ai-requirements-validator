Документ «{{ doc_name }}» (номер строки | текст):
<document>
{{ text }}
</document>

Требования (ID отчёта — ID в документе — тип — строки — краткая формулировка):
{% for r in all_reqs %}
- {{ r.rid }} — {{ r.source_id or "—" }} — {{ r.type }} — {{ r.lines }} — {{ r.summary }}
{% endfor %}

Все замечания проверки (ID — критерий — серьёзность — суть — требования):
{% for f in findings %}
- {{ f.fid }} — {{ f.criterion }} — {{ f.severity }} — {{ f.title }} — {{ f.rids }}
{% endfor %}

Требования для трассировки к критериям приёмки: {{ trace_rids | join(", ") }}
Критерии приёмки: {{ acceptance_rids | join(", ") if acceptance_rids else "в документе нет" }}
{% if checklist %}

Пункты чек-листа ревью из документа:
{% for item in checklist %}
- {{ item }}
{% endfor %}
{% endif %}

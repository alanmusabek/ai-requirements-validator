Документ «{{ doc_name }}». Требований: {{ n_reqs }}. Замечаний: {{ n_findings }} (критичных: {{ n_crit }}, существенных: {{ n_major }}, незначительных: {{ n_minor }}).

Вердикт по правилу: {{ readiness }}.
Правило: {{ rule }}

Критичные и существенные замечания (ID — критерий — серьёзность — суть — требования):
{% for f in findings %}
- {{ f.fid }} — {{ f.criterion }} — {{ f.severity }} — {{ f.title }} — {{ f.rids }}{% if f.question %}; вопрос: {{ f.question }}{% endif %}

{% endfor %}

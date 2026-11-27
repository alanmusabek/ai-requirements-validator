Документ «{{ doc_name }}» (номер строки | текст):
<document>
{{ text }}
</document>

Требования (ID отчёта — ID в документе — строки — краткая формулировка):
{% for r in all_reqs %}
- {{ r.rid }} — {{ r.source_id or "—" }} — {{ r.lines }} — {{ r.summary }}
{% endfor %}

Замечания на перепроверку:
{% for f in findings %}

[{{ f.fid }}] критерий: {{ f.criterion }}; серьёзность: {{ f.severity }}; требования: {{ f.rids }}; строка {{ f.line }}
Суть: {{ f.title }}
Цитата: «{{ f.quote }}»
Пояснение: {{ f.explanation }}
{% endfor %}

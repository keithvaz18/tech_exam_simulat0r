"""Append CCAR-F gap questions (coverage_arch_found2.Q) to the foundation bank. Idempotent.
Run from the project root: python add_arch_found_gap_questions.py"""
import json, re, glob, collections
import coverage_arch_found2 as m
def norm(s): return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]+', ' ', s.lower())).strip()
def load(p):
    t = open(p, encoding='utf-8-sig').read(); s = t.find('[', t.find('const questionBank'))
    b, n = json.JSONDecoder().raw_decode(t[s:]); return t, s, n, b
path = 'js/questionBank_claude_architect.js'
t, s, n, bank = load(path)
seen = set(norm(q['question']) for f in glob.glob('js/questionBank_claude_*.js') for q in load(f)[3])
todo = [x for x in m.Q if norm(x[3]) not in seen]
if not todo: print('nothing to add'); raise SystemExit
assert len(todo) == len(m.Q), 'partial overlap'
nid = max(q['id'] for q in bank) + 1; cyc = [3, 1, 0, 2]; new = []; ids = collections.OrderedDict()
for i, (key, cat, diff, qt, right, wrong, expl) in enumerate(todo):
    assert len(wrong) == 3
    p = cyc[i % 4] if (i // 4) % 2 == 0 else cyc[(i + 1) % 4]
    o = list(wrong); o.insert(p, right)
    new.append({"id": nid, "difficulty": diff, "category": cat, "question": qt, "options": o, "answer": p, "explanation": expl})
    ids.setdefault(key, []).append(nid); nid += 1
out = t[:s] + json.dumps(bank + new, indent=2, ensure_ascii=False) + t[s + n:]
out = re.sub(r'\d+ professional-level practice MCQs', f'{len(bank)+len(new)} professional-level practice MCQs', out, count=1)
out = re.sub(r'// \d+-question bank\.', f'// {len(bank)+len(new)}-question bank.', out, count=1)
open(path, 'w', encoding='utf-8').write(out)
print(len(bank), '->', len(bank) + len(new), dict(ids))

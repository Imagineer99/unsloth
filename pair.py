import importlib.metadata as m, re, sys
n=lambda s: tuple(int(x) for x in re.findall('[0-9]+', s)[:4])
q=next(r for r in m.requires('unsloth') if re.match('unsloth[-_]zoo *>=', r) and ';' not in r)
u, z = m.version('unsloth'), m.version('unsloth_zoo')
ok = n(z) >= n(q.split('>=')[1]) and u == sys.argv[1]
L = ' '.join(['CACHE PAIR', 'PASS' if ok else 'FAIL', sys.argv[2], u, z, q])
print(L)
open('api.log', 'a').write(L + chr(10))
sys.exit(not ok)

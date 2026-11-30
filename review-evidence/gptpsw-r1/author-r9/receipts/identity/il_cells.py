import re,sys,collections
t=open(sys.argv[1]).read()
for m in re.finditer(r'^module (\S+)\n(.*?)^end\n', t, re.S|re.M):
    if sys.argv[2] not in m.group(1): continue
    c=collections.Counter(re.findall(r'^\s*cell (\S+) ', m.group(2), re.M))
    w=len(re.findall(r'^\s*wire ', m.group(2), re.M))
    print(m.group(1)[-60:], 'wires', w, dict(sorted(c.items())))

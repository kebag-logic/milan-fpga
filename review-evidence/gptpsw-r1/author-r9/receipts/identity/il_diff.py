import re,sys,difflib
AUTO = re.compile(r'\$[a-z_0-9]+(?:\$[^\s$]+)*\$[0-9]+')
def body(f,name):
    t=open(f).read()
    m=re.search(r'^module '+re.escape(name)+r'\n(.*?)^end\n', t, re.S|re.M); b=m.group(1)
    seen={}; return AUTO.sub(lambda a: seen.setdefault(a.group(0), f'$n{len(seen)}'), b).splitlines()
a=body(sys.argv[1],sys.argv[3]); b=body(sys.argv[2],sys.argv[3])
d=list(difflib.unified_diff(a,b,lineterm='',n=0)); print(len(a),len(b),'diff lines',len(d)); print('\n'.join(d[:int(sys.argv[4]) if len(sys.argv)>4 else 30]))

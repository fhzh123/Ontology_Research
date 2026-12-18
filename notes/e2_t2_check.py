import json,re,sqlite3,sys,statistics
sys.path.insert(0,'.')
from kms.v2.evidence import collect_evidence
M='/Users/selectstar/Github/.worktrees/Ontology_Engineering-Manager/out/v1_full/eval/eval_result.json'
res=json.load(open(M))['items']
gold={json.loads(l)['id']:json.loads(l) for l in open('kms/eval/golden_cqs.jsonl')}
c=sqlite3.connect('/tmp/e2/kms.db'); c.row_factory=sqlite3.Row
norm=lambda s:re.sub(r'\s+','',s)
def run(sel,label):
    print('==',label,len(sel)); ms=[];hp=hm=0
    for r in sel:
        g=gold[r['id']]; p=collect_evidence(c,g['question']); ms.append(p.ms)
        txt=norm(p.to_prompt()+' '.join(i.quote for i in p.items))
        pages={(i.doc_id,i.page) for i in p.items if i.doc_id}
        gp={(s['doc_id'],s['page']) for s in g['source']}
        mc=g.get('must_contain',[]); hit=[m for m in mc if norm(m) in txt]
        pg=bool(gp&pages); full=len(hit)==len(mc)
        hp+=pg; hm+=full
        print(r['id'],r['tier'],'page' if pg else 'NOPAGE','mc %d/%d'%(len(hit),len(mc)),'items',len(p.items),'chars',p.chars,'%.0fms'%p.ms, '' if full else 'MISS:'+str([m for m in mc if m not in hit])[:80])
    print('page-hit',hp,'/',len(sel),' all-must_contain',hm,'/',len(sel),' p50ms',statistics.median(ms),'max',max(ms))
t2=[r for r in res if r['tier']=='T2-sql' and r.get('llm_correct')]
run(t2,'v1 T2 llm-correct')
if len(sys.argv)>1: run([r for r in res if r.get('llm_correct') and r['tier']!='T2-sql'],'other correct')

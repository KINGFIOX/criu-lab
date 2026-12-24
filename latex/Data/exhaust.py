import itertools,os,sys,tempfile
from pathlib import Path
source=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(source/x) for x in ['lib','crit','test/others/crit']]
import crit_merge_tests as c
count=0
for a,b in itertools.product(range(16),repeat=2):
    with tempfile.TemporaryDirectory() as tmp:
        state=[None]*4
        parent=None
        for d,mask in enumerate([15,a,b]):
            payload=b''
            entries=[]
            for i in range(4):
                local=mask & (1<<i)
                flag=c.PE_PRESENT if local else c.PE_PARENT
                if local:
                    state[i]=c.page(1+4*d+i)
                    payload+=state[i]
                if entries and entries[-1]['flags']==flag:
                    entries[-1]['nr_pages']+=1
                    entries[-1]['compat_nr_pages']+=1
                else:entries.append(c.entry(i,1,flag))
            path=Path(tmp)/str(d)
            c.snapshot(path,entries,payload,parent)
            parent=path
        out=Path(tmp)/'out'
        status,err=c.merge(str(parent),str(out))
        assert status==0,err
        e,data=c.merged_images(out)
        assert data==b''.join(state)
        assert len(e)==1 and e[0]['vaddr']==c.BASE and e[0]['nr_pages']==4 and e[0]['flags']==4
        assert not os.path.lexists(out/'parent')
        count+=1
print(count,'chains;',count*4,'pages;',count*4*c.PAGE_SIZE,'bytes verified')

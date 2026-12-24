import sys,os,time,ctypes,json,shutil,subprocess
from pathlib import Path
from ckptd.workload import WorkloadSpec,start_workload,request_status,stop_workload
from ckptd.criu import CriuTool
from ckptd.store import tree_bytes
rep,disable=map(int,sys.argv[1:])
base=Path('/lab')/f'pair{rep}-{disable}'
base.mkdir()
spec=WorkloadSpec(Path('/usr/local/bin/mpc'),2,8,12,base/'status')
tool=CriuTool(Path('/lab/tools'))
print(Path('/proc/sys/kernel/random/boot_id').read_text().strip(),os.uname().release,os.cpu_count(),os.sysconf('SC_PAGE_SIZE'))
print(Path('/sys/kernel/mm/transparent_hugepage/enabled').read_text().strip())
print(subprocess.check_output([tool.criu,'--version'],text=True).strip())
lib=ctypes.CDLL(None)
if disable: assert lib.prctl(41,1,0,0,0)==0
p=start_workload(spec)
if disable: assert lib.prctl(41,0,0,0,0)==0
time.sleep(.5)
children=Path(f'/proc/{p.pid}/task/{p.pid}/children').read_text().split()
huge=sum(int(x.split()[1]) for c in children for x in Path(f'/proc/{c}/smaps_rollup').read_text().splitlines() if x.startswith('AnonHugePages:'))
parent=None
rows=[]
for n in range(4):
    layer=base/str(n)
    tool.checkpoint('dump',p.pid,layer,parent,('-R',))
    stats=tool.dump_stats(layer)
    rows.append([stats['pages_written'],stats.get('pages_skipped_parent'),stats['frozen_time'],tree_bytes(layer)])
    print(rows[-1])
    parent=layer
    if n<3:time.sleep(.5)
p.terminate()
p.wait(timeout=5)
out=base/'out'
start=time.monotonic_ns()
tool.merge(parent,out)
ms=(time.monotonic_ns()-start)/1e6
size=tree_bytes(out)
assert not os.path.lexists(out/'parent')
for i in range(4):shutil.rmtree(base/str(i))
pid=tool.restore(out)
a=request_status(pid,spec.status_path)
time.sleep(.25)
b=request_status(pid,spec.status_path)
stop_workload(pid)
assert pid==p.pid and a['verdict']==b['verdict']=='PASS' and len(a['generations'])==len(b['generations'])==2 and all(x<y for x,y in zip(a['generations'],b['generations']))
print(json.dumps(dict(rep=rep,disable=disable,huge=huge,rows=rows,ms=ms,size=size,a=a,b=b)))
shutil.rmtree(base)

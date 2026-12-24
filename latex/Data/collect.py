import sys,subprocess
from pathlib import Path
home=Path(__file__).resolve().parent
repo=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(repo/'ckptd/tests/e2e'),str(repo/'workload/live-migration')]
import conftest as cf,live_migrate as lab
for i in range(5):
    with cf.guest(lab,cf.payload()) as vm:
        for j in [i%2,1-i%2]:
            p=subprocess.run(['docker','exec','-i','-w','/lab',vm.node.name,'python3','-u','-',str(i),str(j)],input=(home/'sample.py').read_bytes(),capture_output=True)
            print(p.stdout.decode(),p.stderr.decode(),flush=True)
            (home/f'pair{i}-{j}.log').write_bytes(p.stdout+p.stderr)
            p.check_returncode()

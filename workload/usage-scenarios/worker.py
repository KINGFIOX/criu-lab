import ctypes
import os
import time
from pathlib import Path


def reply():
    Path('pending').write_text(f'{os.getpid()} {token} {value}\n')
    Path('pending').replace('reply')


token = os.urandom(8).hex()
table = [i * i for i in range(100000)]
value = table[10]
if Path('math.so').exists():
    library = ctypes.CDLL('./math.so')
    library.sqrt.restype = ctypes.c_double
reply()
while True:
    if not Path('request').exists():
        time.sleep(0.02)
        continue
    command = Path('request').read_text().strip()
    Path('request').unlink()
    if command == 'add':
        value += 1
    elif command == 'sqrt':
        value = int(library.sqrt(ctypes.c_double(value)))
    elif command == 'hang':
        reader, writer = os.pipe()
        Path('fds').write_text(f'{reader} {writer}')
        os.read(reader, 1)
        os.close(reader)
        os.close(writer)
    elif command != 'get':
        raise ValueError(command)
    reply()
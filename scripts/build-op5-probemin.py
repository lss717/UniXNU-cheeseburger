#!/usr/bin/env python3
"""H773: build and bundle the minimal probe TU (libNativeProbeMin.late.a)."""
import os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def run(cmd):
    r=subprocess.run([str(c) for c in cmd],capture_output=True,text=True)
    sys.stdout.write(r.stdout[-2000:]); sys.stderr.write(r.stderr[-2000:])
    if r.returncode!=0: raise SystemExit('failed: '+' '.join(str(c) for c in cmd))
    return r.stdout
# H776-R2: LINKEDIT-invisible probe TU.
# Step 1: compile through the shared recipe once (-Werror + ARM64/iOS17 object audit gate).
out=ROOT/'build/native-probe-min'
run(['python3',ROOT/'scripts/build-arm-driver.py','NativeProbeMin'])
import json
cmd=json.loads((out/'compile-command.json').read_text())
# Step 2: recompile the SAME audited source with the exact recorded command but -g0,
# so no debug nlist entries enter the kernel __LINKEDIT (H773 lesson: -g added 0x17b0,
# overrunning the 0x5e0 gap and cascading PLK file/VM shifts).
cmd=[('-g0' if c=='-g' else c) for c in cmd]
obj2=out/'NativeProbeMin.o2'
cmd2=list(cmd); 
for i,a in enumerate(cmd2):
    if a.endswith('NativeProbeMin.o'): cmd2[i]=str(obj2)
subprocess.run([str(c) for c in cmd2],check=True,cwd=str(ROOT/'.cache/xnu-work/osfmk'))
late=out/'NativeProbeMin.late.o'
llvm=os.environ.get('LLVM_BIN')
def tool(name):
    for cand in [f'{name}-mp-20',name]:
        q=subprocess.run(['which',cand],capture_output=True,text=True).stdout.strip()
        if q: return q
    raise SystemExit('missing '+name)
run([tool('llvm-objcopy'),'--remove-section=__DATA,__mod_init_func',str(obj2),str(late)])
# sanity: no DWARF/debug sections remain
sec=subprocess.run([tool('llvm-objdump'),'-h',str(late)],capture_output=True,text=True).stdout
assert '__DWARF' not in sec, 'debug sections survived'
run(['xcrun','ar','rcs',str(out/'libNativeProbeMin.late.a'),str(late)])
print('PASS probemin archive (R2 linkedit-neutral)',out/'libNativeProbeMin.late.a')

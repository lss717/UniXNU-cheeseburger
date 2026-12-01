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
# compile through the shared recipe (writes build/native-probe-min/NativeProbeMin.o etc.)
src=ROOT.parent/'UniXNU/drivers/NativeProbeMin/NativeProbeMin.cpp'
out=ROOT/'build/native-probe-min'
run(['python3',ROOT/'scripts/build-arm-driver.py','NativeProbeMin'])
# locate the produced object
objs=list(out.glob('*.o'))
assert objs,'no object under '+str(out)
obj=objs[0]
late=out/(obj.stem+'.late.o')
llvm=os.environ.get('LLVM_BIN')
def tool(name):
    for cand in [f'{name}-mp-20',name]:
        q=subprocess.run(['which',cand],capture_output=True,text=True).stdout.strip()
        if q: return q
    raise SystemExit('missing '+name)
run([tool('llvm-objcopy'),'--remove-section=__DATA,__mod_init_func',str(obj),str(late)])
run(['xcrun','ar','rcs',str(out/'libNativeProbeMin.late.a'),str(late)])
print('PASS probemin archive',out/'libNativeProbeMin.late.a')

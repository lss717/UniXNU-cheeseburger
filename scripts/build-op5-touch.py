#!/usr/bin/env python3
"""H764: qualify and bundle the OP5 touch archives.

Runs the original HID qualification (scripts/build-native-hid-input.py, core),
compiles NativeTouchSyna through the same arm-driver recipe, converts both to
deferred-registration ("late") objects exactly like the display archives, and
emits the two -force_load archives that build-xnu-4k-baseline.sh links.
"""
import hashlib,json,os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def run(cmd):
    r=subprocess.run([str(c) for c in cmd],capture_output=True,text=True)
    if r.returncode!=0:
        sys.stderr.write(r.stdout[-3000:]+r.stderr[-3000:])
        raise SystemExit('command failed: '+' '.join(str(c) for c in cmd))
    return r.stdout
# 1. HID qualification and objects (also writes OriginalHidDeviceABI.h).
# H764-T decoupling: TOUCH_SKIP_HID=1 builds the touch archive alone
# (HID ABI qualification for 21H461 is a separate work item).
import os as _os
if _os.environ.get('TOUCH_SKIP_HID')=='1':
    print('SKIP: hid qualification (TOUCH_SKIP_HID=1)')
else:
    print(run(['python3',ROOT/'scripts/build-native-hid-input.py']),end='')
# 2. NativeTouchSyna compile + object audit via the shared recipe
print(run(['python3',ROOT/'scripts/build-arm-driver.py','NativeTouchSyna']),end='')
import shutil
def findObjcopy():
    for cand in ('llvm-objcopy','llvm-objcopy-mp-20','llvm-objcopy-mp-19','llvm-objcopy-mp'):
        w=shutil.which(cand)
        if w:return w
    try:
        w=shutil.which(run(['brew','--prefix','llvm']).strip() and 'x')  # never
    except Exception: pass
    try:
        prefix=run(['brew','--prefix','llvm']).strip()
        c=str(Path(prefix)/'bin'/'llvm-objcopy')
        if Path(c).is_file():return c
    except Exception: pass
    raise SystemExit('llvm-objcopy not found (set LLVM_OBJCOPY)')
OBJCOPY=os.environ.get('LLVM_OBJCOPY') or findObjcopy()
touch=ROOT/'build/native-touch-syna';touch.mkdir(exist_ok=True)
hid=ROOT/'build/native-hid-input'
run([OBJCOPY,'--remove-section=__DATA,__mod_init_func',
     '--globalize-symbol=__GLOBAL__sub_I_NativeTouchSyna.cpp',
     touch/'NativeTouchSyna.o',touch/'NativeTouchSyna.late.o'])
run(['xcrun','ar','rcs',touch/'libNativeTouchSyna.late.a',touch/'NativeTouchSyna.late.o'])
if _os.environ.get('TOUCH_SKIP_HID')!='1':
    run(['xcrun','ar','rcs',hid/'libNativeHidInput.late.a',hid/'NativeHidInput.late.o',hid/'hid-original-bindings.o'])
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
report={'touch_archive_sha256':sha(touch/'libNativeTouchSyna.late.a'),
        'hid_archive_sha256':(sha(hid/'libNativeHidInput.late.a') if (hid/'libNativeHidInput.late.a').is_file() else None),
        'source_sha256':sha(ROOT/'drivers/NativeTouchSyna/NativeTouchSyna.cpp'),
        'hid_source_sha256':sha(ROOT/'drivers/NativeHidInput/NativeHidInput.cpp')}
(touch/'build-report.json').write_text(json.dumps(report,indent=2)+'\n')
print('PASS: touch archives',json.dumps(report,indent=2))
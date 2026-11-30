#!/usr/bin/env python3
"""Generate the minimal cheeseburger (MSM8998) hardware Apple-format DT for the first boot.

The tree mirrors the proven QEMU entry fixture structure (the required nodes and
properties the XNU boot converged on) with pinned MSM8998 values from the OnePlus 5
board DT and the values measured on the phone:

  - GICv3 distributor 0x17a00000/0x10000, redistributor 0x17b00000/0x100000,
    stride 0x20000 (arm-io child offsets under an APSS range at 0x17000000)
  - CPU timebase 19200000 Hz
  - DRAM base 0x80000000; the size comes from --dram-size (8 GiB installed)
  - UFS HC 0x1da4000/0x2500 and PHY 0x1da7000/0x1000 (B5 matches the node, the
    driver owns the addresses)

This is first-boot bring-up data: the platform has no matching platform expert yet,
so the kernel is expected to reach the video console and report the genuine
missing-driver panic on screen.  --ipad-identity selects the iPad7,1 route
identity used by the OS/SystemOS fixture.
"""
from pathlib import Path
import argparse
import os
import struct
import zlib

ROOT = Path(__file__).resolve().parents[1]

DRAM_BASE = 0x80000000
ARMIO_BASE = 0x17000000          # APSS peripheral block containing the GIC and UFS
GIC_DIST = 0x17A00000
GIC_DIST_SIZE = 0x10000
GIC_REDIST = 0x17B00000
GIC_REDIST_SIZE = 0x100000
REDIST_STRIDE = 0x20000
TIMEBASE = 19200000
UFS_HC = 0x1DA4000
UFS_HC_SIZE = 0x2500
UFS_PHY = 0x1DA7000
UFS_PHY_SIZE = 0x1000


def node(name, properties=(), children=()):
    properties = [('name', name.encode() + b'\0'), *properties]
    result = struct.pack('<II', len(properties), len(children))
    for key, data in properties:
        result += struct.pack('<32sI', key.encode(), len(data))
        result += data + bytes(-len(data) % 4)
    return result + b''.join(children)


def empty_nvram_proxy():
    """A fresh volatile CHRP bank for upstream IODTNVRAM, with no controller."""
    def header(name, size):
        raw = bytearray(struct.pack('<BBH12s', 0x70, 0, size // 16, name))
        checksum = sum(raw)
        while checksum > 255:
            checksum = (checksum & 255) + (checksum >> 8)
        raw[1] = checksum
        return raw

    image = bytearray(8192)
    image[:16] = header(b'nvram', 32)
    image[32:48] = header(b'common', 16 + 2048)
    free_at = 32 + 16 + 2048
    image[free_at:free_at + 16] = header(b'free', len(image) - free_at)
    struct.pack_into('<I', image, 16, zlib.adler32(image[20:]))
    return [('nvram-bank-size', struct.pack('<I', len(image))),
            ('nvram-bank-count', struct.pack('<I', 1)),
            ('nvram-current-bank', struct.pack('<I', 0)),
            ('nvram-proxy-data', bytes(image))]


def gpu_nodes():
    """A540 provider references copied from the OnePlus 5 Android boot DT."""
    return [
        node('kgsl-3d0', [
            ('compatible', b'qcom,adreno-540.1\0qcom,kgsl-3d0\0'),
            ('reg', struct.pack('<QQ', 0, 0x40000)),
            ('qcom,chipid', struct.pack('<I', 0x5040001)),
            ('qcom,gpmu-firmware', b'a540_gpmu.fw2\0'),
            ('qcom,zap-shader', b'a540_zap\0'),
            ('status', b'okay\0')]),
        node('gpucc', [
            ('compatible', b'qcom,gpucc-8998-v2\0'),
            ('reg', struct.pack('<QQ', 0x65000, 0x9000)),
            ('status', b'okay\0')]),
        node('gfxcc', [
            ('compatible', b'qcom,gfxcc-8998-v2\0'),
            ('reg', struct.pack('<QQ', 0x65000, 0x9000)),
            ('status', b'okay\0')]),
        node('kgsl-iommu', [
            ('compatible', b'qcom,kgsl-smmu-v2\0'),
            ('reg', struct.pack('<QQ', 0x40000, 0x10000)),
            ('status', b'okay\0')]),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path,
                        default=ROOT / 'build/cheeseburger/boot/kernel.macho.adt')
    parser.add_argument('--dram-size', type=lambda value: int(value, 0), required=True,
                        help='Actual observed DRAM size, e.g. 0x230000000')
    parser.add_argument('--owned-memory-size', type=lambda value: int(value, 0), default=None,
                        help='Explicit DarwinBoot contiguous window request, 256 MiB..8 GiB in 2 MiB steps')
    parser.add_argument('--root-match-volume-uuid', default=None,
                        help='/chosen/root-matching: select the root by the UUID of an IOMedia (the standard source mechanism)')
    parser.add_argument('--unique-chip-id', type=lambda value: int(value, 16), default=None,
                        help='/chosen/unique-chip-id (8 bytes) and --chip-id (4 bytes) seed XNU IOPlatformUUID; software identity seeds, not Apple silicon IDs')
    parser.add_argument('--chip-id', type=lambda value: int(value, 16), default=None)
    parser.add_argument('--gpu', action='store_true', help='Add the A540 GPU/GPUCC provider reference node (diagnostic; no hardware init)')
    parser.add_argument('--ipad-identity', action='store_true',
                        help='/product and /buttons describe an iPad-class device without a Home button (MobileGestalt reads these from the tree); '
                             'values follow the unchanged iPad7,1 tree, the panel geometry and button set are this board\'s')
    parser.add_argument('--cpu-regs', default='0',
                        help='Comma-separated CPU MPIDR affinity values (the /cpus reg of each core); the first is the running boot CPU. '
                             'MSM8998 numbers Kryo Gold cores 0..3 in Affinity0 and Silver cores 0x100..0x103. More than one adds /psci')
    parser.add_argument('--psci-method', choices=['smc', 'hvc'], default='smc',
                        help='/psci method used by the secondary-CPU start (the board DT declares smc)')
    parser.add_argument('--packed-data-ramdisk', action='store_true', help='Hand off validated DBRDISK1 bytes to the native sparse block driver, without a dense memdev alias')
    parser.add_argument('--data-ramdisk', action='store_true',
                        help='/chosen/memory-map RAMDisk placeholder; the loader fills in the real range for a scratch Data seed')
    parser.add_argument('--persistent-data', action='store_true',
                        help='The Data disk keeps its writes across boots: no ephemeral-storage, so first-boot data migration runs')
    parser.add_argument('--trust-cache', action='store_true', help='Zeroed TrustCache sidecar handoff placeholder')
    parser.add_argument('--gpu-addon', action='store_true', help='Zeroed GpuAddon sidecar handoff placeholder (the loader fills in kernel.macho.gpuaddon)')
    parser.add_argument('--text-fixup', action='append', default=[],
                        help='/chosen/text-fixups entry <file name>,<file offset>,<original>,<replacement> for the kernel\'s signed-text fixups')
    args = parser.parse_args()
    if (args.unique_chip_id is None) != (args.chip_id is None):
        parser.error('--unique-chip-id and --chip-id must be supplied together')
    if args.unique_chip_id is not None and not (0 < args.unique_chip_id < 1 << 64 and 0 < args.chip_id < 1 << 32):
        parser.error('--unique-chip-id must fit 8 bytes and --chip-id 4 bytes, both nonzero')
    if args.owned_memory_size is not None and (
            not 0x10000000 <= args.owned_memory_size <= 0x200000000
            or args.owned_memory_size % 0x200000):
        parser.error('Owned memory must be 256 MiB to 8 GiB, aligned to 2 MiB')

    try:
        cpu_regs = [int(value, 0) for value in args.cpu_regs.split(',')]
    except ValueError:
        parser.error('--cpu-regs must be integers')
    if (not cpu_regs or cpu_regs[0] != 0 or len(set(cpu_regs)) != len(cpu_regs) or len(cpu_regs) > 8
            or any(reg < 0 or reg > 0xffff for reg in cpu_regs)):
        parser.error('--cpu-regs: up to eight distinct MPIDR affinity values, boot CPU 0 first')
    cpus = [node('cpu%d' % index, [('state', b'running\0' if index == 0 else b'waiting\0'),
                                   ('reg', struct.pack('<I', reg)),
                                   ('device_type', b'cpu\0'),
                                   ('compatible', b'arm,cortex-a73\0' if reg < 0x100 else b'arm,cortex-a53\0'),
                                   ('timebase-frequency', struct.pack('<I', TIMEBASE))])
            for index, reg in enumerate(cpu_regs)]
    seed_hex = os.environ.get('CHEESEBURGER_RANDOM_SEED')
    if seed_hex:
        random_seed = bytes.fromhex(seed_hex)
        if len(random_seed) != 64:
            parser.error('CHEESEBURGER_RANDOM_SEED must be 64 bytes of hex')
    else:
        random_seed = os.urandom(64)

    tree = node('device-tree', [
        # hw.product/hw.machine/hw.target come from the root 'model'/'target-type' (IODTPlatformExpert);
        # libMobileGestalt prefix-matches hw.product against iPhone/iPod/iPad, so the iPad identity needs both here.
        ('model', b'iPad7,1\0' if args.ipad_identity else b'cheeseburger-first-boot\0'),
        *([('target-type', b'J120\0')] if args.ipad_identity else []),
        # Root compatible strings of the compiled board DT (oneplus,cheeseburger / qcom,msm8998).
        ('compatible', b'oneplus,cheeseburger\0qcom,msm8998\0'),
        # The guarded PMGR provider matches this board marker (NUL-terminated).
        ('unixnu,board-id', b'oneplus,cheeseburger\0'),
        ('#address-cells', struct.pack('<I', 2)),
        ('#size-cells', struct.pack('<I', 2)),
    ], [
        node('chosen', [('random-seed', random_seed),
                        # Without these XNU never publishes IOPlatformUUID and gethostuuid() blocks forever
                        # for callers (configd) that pass a zero timeout.
                        *([('unique-chip-id', struct.pack('<Q', args.unique_chip_id)), ('chip-id', struct.pack('<I', args.chip_id))]
                          if args.unique_chip_id is not None else []),
                        # H322: MobileGestalt resolves the Wi-Fi/Bluetooth MAC from these two properties and,
                        # when they are absent, waits for an IONetworkController that this board never
                        # publishes - once per question, while launchservicesd seeds its database.
                        # ios-sweet records the same stall and fixes it the same way (tools/mkadt.py);
                        # these are locally administered addresses, not hardware identities.
                        ('mac-address-wifi0', bytes([0x02, 0x00, 0x00, 0x00, 0x00, 0x01])),
                        ('mac-address-bluetooth0', bytes([0x02, 0x00, 0x00, 0x00, 0x00, 0x02])),
                        # This boots the normal target OS. Volatile Data is
                        # described separately by ephemeral-storage below.
                        ('osenvironment', b'main\0'),
                        # Bring-up placeholder for the owner boot manifest hash; mount-phase-1
                        # requires the property to exist. Replace with the real owner manifest later.
                        ('boot-manifest-hash', bytes(48)),
                        # Security status as on a dev-fused, undemoted board (tuple 0,0,1,1), as read by MobileGestalt: mobileactivationd's
                        # DeviceType then takes its native "Hactivation" branch (Activated without an activation record; no SEP or
                        # baseband). Values established on hardware by github.com/dipa-studio/ios-sweet (tools/mkadt.py).
                        *([('certificate-production-status', struct.pack('<I', 0)), ('effective-production-status-ap', struct.pack('<I', 0)),
                           ('certificate-security-mode', struct.pack('<I', 1)), ('effective-security-mode-sep', struct.pack('<I', 1))]
                          if args.ipad_identity else []),
                        # This property describes the actual volatile Data RAM disk. A persistent one is not ephemeral: with the property
                        # datamigrator skips every migration (os_variant_uses_ephemeral_storage), so the staged system apps never install.
                        *([('ephemeral-storage', struct.pack('<I', 1))]
                          if (args.data_ramdisk or args.packed_data_ramdisk) and not args.persistent_data else []),
                        *( [('darwinboot-memory-size', struct.pack('<Q', args.owned_memory_size))]
                           if args.owned_memory_size else [] ),
                        ('dram-base', struct.pack('<Q', DRAM_BASE)),
                        ('dram-size', struct.pack('<Q', args.dram_size)),
                        # Diagnostic bring-up: make PE_i_can_has_debugger() true so
                        # AMFI accepts cs_enforcement_disable; final builds must not
                        # rely on this.
                        ('debug-enabled', struct.pack('<I', 1)),
                        # Image4 hash algorithm. The target iPad's DT specifies sha2-384 in /chosen; this
                        # selects the algorithm only and asserts nothing about Apple silicon or fuses.
                        ('crypto-hash-method', b'sha2-384\0'),
        # Original SystemVolume root-hash IM4P from the target IPSW.
        # APFS reads /chosen/system-volume-auth-blob during root import.
        *([('system-volume-auth-blob', (ROOT / 'scripts/data/SystemVolume.im4p').read_bytes())]
          if (ROOT / 'scripts/data/SystemVolume.im4p').is_file() else []),
                        *( [('root-matching', ('<dict><key>IOProviderClass</key><string>IOMedia</string>'
                                               '<key>IOPropertyMatch</key><dict><key>UUID</key><string>' +
                                               args.root_match_volume_uuid.upper() + '</string></dict></dict>\0').encode())]
                           if args.root_match_volume_uuid else [] ),
                        # Strict policy for the original AMFI: platform code only. This keeps AMFI
                        # enforcing; it does not relax it.
                        ('amfi-only-platform-code', struct.pack('<I', 1)),
                        *([('text-fixups', b''.join(f.encode() + b'\0' for f in args.text_fixup))] if args.text_fixup else []),
                        *empty_nvram_proxy()],
             [node('memory-map', ([("PackedRAMDisk" if args.packed_data_ramdisk else "RAMDisk", bytes(16))] if (args.data_ramdisk or args.packed_data_ramdisk) else []) +
                                 ([('TrustCache', bytes(16))] if args.trust_cache else []) +
                                 ([('GpuAddon', bytes(16))] if args.gpu_addon else [])),
              # Read by the original AppleImage4 at start-up; present and empty here.
              node('manifest-properties'),
              # Relax SIP enough for the kernel shared_region path to map the
              # dyld shared cache; values mirror ios-sweet's 0032r ADT fix.
              node('asmb', [('lp-sip0', struct.pack('<Q', 0x6f)),
                            ('lp-sip1', struct.pack('<I', 1))])]),
        node('cpus', children=cpus),
        *([node('psci', [('compatible', b'arm,psci-1.0\0'), ('method', args.psci_method.encode() + b'\0')])] if len(cpus) > 1 else []),
        # Suspend/resume is not implemented for this board. Use the original
        # root-domain policy input rather than allowing the CPU to park forever.
        # kern.maxvnodes: this kernel is built with CONFIG_VNODES=1024 (xsmall), so desiredvnodes clips to 1024 and the desktop's
        # ~1950 live vnodes made vnode jetsam kill idle daemons about once a second (int-102 log). XNU reads the value from /defaults
        # before it clips; this is its own formula, memory/64K + 1024, for the iPad7,1's 4 GiB.
        node('defaults', [('sleep-disabled', struct.pack('<I', 1)), ('kern.maxvnodes', struct.pack('<I', 66560))]),
        node('options', []),
        # The original AppleImage4 panics without a product node. Name and model are the
        # board DT's own strings.
        *( [node('buttons', [('compatible', b'buttons\0'), ('device_type', b'buttons\0'),
                             # No 'menu' entry: the OnePlus 5 has no Home button. 2 = the non-mechanical answer BSPlatform passes through.
                             ('button-names', b'hold\0voldown\0volup\0'),
                             ('home-button-type', struct.pack('<I', 2))])] if args.ipad_identity else [] ),
        node('product', [('product-name', b'iPad Pro (12.9-inch) (2nd generation)\0' if args.ipad_identity else b'OnePlus 5\0'),
                         ('model', b'oneplus,cheeseburger\0'),
                         *( [('product-description', b'iPad Pro (12.9-inch) (2nd generation)\0'),
                             ('artwork-device-idiom', b'pad\0'),
                             ('artwork-device-subtype', struct.pack('<I', 1920)),
                             ('artwork-scale-factor', struct.pack('<I', 2)),
                             ('artwork-display-gamut', b'sRGB\0'), # H759: the OP5 panel is SDR sRGB (as UniXNU-sm-t733/gts7xlwifi/j716f/sirius/UniXNU-Dizi-Ruan): MobileGestalt hasExtendedColorDisplay compares this with P3; with the text fixups' 8-bit BGRA policy the render server draws plain sRGB
                             ('compatible-device-fallback', b'iPad6,7\0'),
                             ('thin-bezel', struct.pack('<I', 1))] if args.ipad_identity else [] )]),
        node('arm-io', [('device_type', b'arm-io\0'),
                        ('#address-cells', struct.pack('<I', 2)),
                        ('#size-cells', struct.pack('<I', 2)),
                        ('ranges', struct.pack('<QQQ', 0, ARMIO_BASE, 0x08000000))],
             [node('intc', [('compatible', b'arm,gic-v3\0'),
                            ('reg', struct.pack('<4Q',
                                                GIC_DIST - ARMIO_BASE, GIC_DIST_SIZE,
                                                GIC_REDIST - ARMIO_BASE, GIC_REDIST_SIZE)),
                            ('redistributor-stride', struct.pack('<Q', REDIST_STRIDE))]),
              # UFS (0x1da4000) lies below the arm-io window (0x17000000), so a child reg
              # offset would be negative. The node exists for IOPlatformDevice matching;
              # NativeUfsProbe takes its physical windows from the board DT constants.
              node('ufshc', [
                  ('compatible', b'qcom,msm8998-ufshc\0qcom,ufshc\0jedec,ufs-2.0\0'),
                  ('p8,msm8998-direct-dma', struct.pack('<I', 1)),
                  ('p8,hc-physical', struct.pack('<Q', UFS_HC)),
                  ('p8,spi-intid', struct.pack('<I', 297)),
                  ('p8,read-only', b''),
                  ('p8,warm-link-only', b''),
                  ('clock-names', b'core_clk\0bus_aggr_clk\0iface_clk\0core_clk_unipro\0ref_clk\0tx_lane0_sync_clk\0rx_lane0_sync_clk\0rx_lane1_sync_clk\0'),
                  ('phy-names', b'ufsphy\0'),
                  ('lanes-per-direction', struct.pack('<I', 2)),
                  ('status', b'okay\0')])]),
        *([node('arm-io-gpu', [('device_type', b'arm-io\0'),
                              ('#address-cells', struct.pack('<I', 2)),
                              ('#size-cells', struct.pack('<I', 2)),
                              ('ranges', struct.pack('<QQQ', 0, 0x5000000, 0x100000))],
                             gpu_nodes())] if args.gpu else []),
    ])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(tree)
    print(f'cheeseburger ADT: {len(tree)} bytes, dram {args.dram_size:#x}, timebase {TIMEBASE}')


if __name__ == '__main__':
    main()

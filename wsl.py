failures=0
import subprocess,pathlib
P=pathlib.Path
s=P('AFTER/install.sh').read_text()
P('dxg').touch()
P('release').write_text('VERSION_ID=22.04\n')
P('cpu').write_text('Strix Halo\n')
P('wsl.exe').write_text("""#!/bin/sh
if [ "$1" = -l ]; then echo Ubuntu-24.04; exit 0; fi
echo "AUTO $*"
exit 42
""")
P('wsl.exe').chmod(0o700)
flags=s[s.index('STUDIO_LOCAL_INSTALL=false'):s.index('case "${UNSLOTH_NO_TORCH')]
fn=s[s.index('_maybe_reroute_strixhalo_to_2404()'):s.index('_maybe_reroute_strixhalo_to_2404 || true')]
fn=fn.replace('/dev/dxg','./dxg').replace('/proc/cpuinfo','./cpu').replace('/opt/rocm','./absent').replace('/etc/os-release','./release')
P('case.sh').write_text(flags+"""
OS=wsl
_has_usable_nvidia_gpu(){ return 1; }
substep(){ echo "$1"; }
"""+fn+"""
_maybe_reroute_strixhalo_to_2404 || true
echo "rc=$_rr_rc skip=$UNSLOTH_SKIP_ROCM_WSL_SETUP"
""")
for sh in ('bash','dash'):
 for args in ([],['--version','2026.12.8'],['--version=2026.12.8']):
  out=subprocess.check_output([sh,'case.sh',*args],env={'PATH':str(P.cwd())+':/usr/bin:/bin'},text=True)
  auto,manual=[x for x in out.splitlines() if 'curl' in x]
  print(sh,args,auto,manual,out.splitlines()[-1],sep=' | ')
  assert ('--version' in auto)==bool(args) and 'rc=42 skip=1' in out
  import shlex
  cmd=shlex.split(manual)
  assert cmd[:6]==['wsl','-d','Ubuntu-24.04','--','bash','-lc']
  assert len(cmd)==7 and cmd[-1]==auto.split('; ')[-1],(manual,auto)
  if args: failures+=int('--version' not in manual or '2026.12.8' not in manual)
  else: assert '--version' not in manual
assert failures==0,f'{failures} pinned manual commands lost the version'

"""Exercise only installer parsing, pin selection and the standard uv invocation."""
import json, os, re, subprocess as sp, sys, zipfile
from pathlib import Path as P
from importlib.metadata import distributions
win = os.name == 'nt'
idx = P('fixtures').resolve()
idx.mkdir(exist_ok=True)
def wheel(name,v,deps=()):
    stem = name.replace('-','_')+'-'+v
    info = stem+'.dist-info/'
    with zipfile.ZipFile(idx/(stem+'-py3-none-any.whl'),'w') as z:
        z.writestr(info+'METADATA',f'Metadata-Version: 2.1\nName: {name}\nVersion: {v}\n'+''.join('Requires-Dist: '+d+'\n' for d in deps))
        z.writestr(info+'WHEEL','Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
        z.writestr(info+'RECORD','')
old,new='2026.12.8','2026.12.13'
floor,latest='2026.12.6','2026.12.10'
wheel('unsloth',old,['unsloth_zoo>='+floor])
wheel('unsloth',new,['unsloth-zoo>='+latest])
for v in floor,latest: wheel('unsloth-zoo',v)
wheel('typer','0.20')
def section(s,a,b):
    i=s.index(a)
    return s[i:s.index(b,i)]
def script(side,after):
    if win:
        s=(side/'install.ps1').read_text(encoding='utf8')
        code="""$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
$VenvDir=$env:HOME_TEST
$VenvPython=$env:PY_TEST
$script:UvExe=(Get-Command uv).Source
$_typerCapSpec='typer<1'
function substep {}
function Write-TauriLog {}
function Write-StudioLine {}
function Exit-InstallFailure { exit 41 }
function Invoke-InstallCommandRetry {param([ScriptBlock]$Command,[string]$Label)
    & $Command 2>&1 | Out-Host
    return $LASTEXITCODE
}
"""
        code+=section(s,'# -- Parse flags --','# Request a specific CPython')
        if after:
            code+=section(s,'function Get-PinnedZooFloor','    } else {\n        Remove-Item -LiteralPath (Join-Path $VenvDir "unsloth_version_pin.json"')+'}\n'
            code+=next(l for l in s.splitlines() if '[string[]]$_pinnedZooArgs =' in l)+'\n'
        code+=next(l for l in s.splitlines() if '$_unslothPkg = if' in l)+'\n'
        code+=next(l for l in s.splitlines() if '--upgrade-package unsloth -- "$_unslothPkg"' in l)+'\nif ($baseInstallExit -ne 0) {exit $baseInstallExit}\n'
        if after:
            code+='function step {}\n'+section(s,'$installedPackageVersion = (& $VenvPython','\n\n')+'\n'
        return code
    s=(side/'install.sh').read_text()
    code='set -e\n'+section(s,'STUDIO_LOCAL_INSTALL=false','case "$'+'{UNSLOTH_NO_TORCH')
    code+="""
_VENV_PY="$PY_TEST"
VENV_DIR="$HOME_TEST"
_UNSLOTH_FEED_CEILING_MARKER="$VENV_DIR/unsloth_feed_ceiling.json"
substep(){ :; }
tauri_log(){ :; }
run_install_cmd_retry(){ shift; "$@"; }
"""
    if after:
        code+=re.search(r'(?ms)^_pin_fetch_failed\(\).*?^\}',s)[0]+'\n'
        code+=section(s,'_pinned_zoo_floor() {','\nelse\n    rm -f "$_UNSLOTH_VERSION_PIN_MARKER"')+'\nfi\n'
    code+=section(s,'        _unsloth_install_pkg="$PACKAGE_NAME"','\n    fi')+'\n'
    if after:
        code+='step(){ :; }\n'+section(s,'_installed_package_version_exit=0','\n\n')+'\n'
    return code
for label in ['BEFORE','AFTER']:
    side=P(label)
    after=label=='AFTER'
    path=P('probe.ps1' if win else 'probe.sh').resolve()
    path.write_text(script(side,after),encoding='utf8')
    for key,args,envpin in [
        ('default',[],''),
        ('cli',['--version',old],''),
        ('env',[],old),
        ('override',['--version='+old],new),
        ('equivalent',['--version',old+'.0'],''),
        ('missing',['--version','2026.12.99'],'')]:
        root=(side/key).resolve()
        sp.run(['uv','venv','--python',sys.executable,str(root)],check=True)
        py=root/('Scripts/python.exe' if win else 'bin/python')
        env=dict(os.environ,UV_NO_INDEX='1',UV_OFFLINE='1',UV_FIND_LINKS=idx.as_uri(),HOME_TEST=str(root),PY_TEST=str(py),UNSLOTH_INSTALL_VERSION=envpin)
        cmd=['pwsh','-NoProfile','-File'] if win else ['sh']
        r=sp.run(cmd+[str(path),*args],env=env)
        if after and key=='missing':
            assert r.returncode==(41 if win else 1) and not (root/'unsloth_version_pin.json').exists()
            print(label,key,'request rejected')
            continue
        r.check_returncode()
        site=next(root.glob('Lib/site-packages' if win else 'lib/python*/site-packages'))
        versions={d.metadata['Name']: d.version for d in distributions(path=[str(site)])}
        pair=versions['unsloth'],versions['unsloth-zoo']
        marker=root/'unsloth_version_pin.json'
        pin=json.loads(marker.read_text())['version'] if marker.exists() else None
        print(label,key,pair,'marker',pin,flush=True)
        pinned=after and key!='default'
        assert pair==((old,floor) if pinned else (new,latest))
        assert (pin is not None)==pinned
        if pinned: assert pin==old

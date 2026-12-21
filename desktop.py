import os, subprocess, re
from pathlib import Path
for label in ('BEFORE','AFTER'):
    side=Path(label)
    src=side/'studio/src-tauri/src/preflight'
    s=(src/'managed.rs').read_text()
    code='''use std::{fs,path::Path};
use serde::{Serialize,Deserialize};
macro_rules! info { ($x:expr)=>{} }
mod version {include!("../studio/src-tauri/src/preflight/version.rs");}
use version::*;
'''
    code+=re.search(r'(?ms)^#\[derive[^\n]+\]\nstruct DesktopCapability \{.*?^\}',s)[0]+'\n'
    code+=s[s.index('fn desktop_capability_stale_reason'):s.index('/// The reason an unbuildable context')]
    code+=re.search(r'(?ms)^    fn healthy_capability\(\).*?^    \}',s)[0]
    code+='''
fn main(){
    for case in ["cli","equivalent","default"] {
        let bin=Path::new(case).join("bin/unsloth");
        let mut c=healthy_capability();
        for v in ["2026.12.8","2026.5.2","2026.12.13"] {
            c.version=Some(v.to_owned());
            let reason=managed_capability_stale_reason(&bin,&c);
            println!("{case} {v} {reason:?}");
            if v=="2026.5.2"{assert_eq!(reason.as_deref(),Some("desktop_backend_version_too_old"));}
            if v=="2026.12.13"{assert!(reason.is_none());}
            if v=="2026.12.8"{
                if case=="equivalent" && cfg!(feature="head") {
                    fs::write("equivalent-result",reason.as_deref().unwrap_or("ready")).unwrap();
                } else {
                    assert_eq!(reason.is_none(),case=="cli" && cfg!(feature="head"));
                }
            }
        }
    }
}
'''
    (side/'src').mkdir(exist_ok=True)
    (side/'src/main.rs').write_text(code)
    (side/'Cargo.toml').write_text('''[package]
name="version-probe"
version="0.1.0"
edition="2021"
[features]
head=[]
[dependencies]
serde={version="1",features=["derive"]}
serde_json="1"
''')
    subprocess.run(['cargo','run','--quiet']+(['--features','head'] if label=='AFTER' else []),cwd=side,check=True,env=dict(os.environ,UNSLOTH_DESKTOP_BACKEND_VERSION='2026.12.13',RUSTFLAGS='-Awarnings',CARGO_TARGET_DIR=str(Path('target').resolve())))
assert Path('AFTER/equivalent-result').read_text()=='ready','Equivalent pin triggers Desktop repair'

import subprocess,os,json,time,shutil,hashlib
from pathlib import Path
out=Path("output/probe")
out.mkdir(parents=True,exist_ok=True)
source=Path("scripts/frontend-canvas-gates.mjs").read_text()
i=source.index("    for (const [name, ...args]")
j=source.index("  } finally {",i)
loop=source[i:j].replace("{ ...process.env, VITE_URL:", "{ ...process.env, CHROME_PATH: process.env.CHROMIUM, VITE_URL:")
Path("scripts/probe-9911.mjs").write_text(source[:i]+"""
    const canvas = async () => {
"""+loop+"""
    };
    const results = await Promise.allSettled([canvas(), ...['undo-depth-issue5769','responsive'].map(name =>
      run(process.execPath, [path.join(root,'rhwp-studio','e2e',name+'.test.mjs'),'--mode=headless'],
        path.join(root,'rhwp-studio'), { ...process.env, VITE_URL:server.url }))]);
    for (const r of results) if (r.status==='rejected') throw r.reason;
"""+source[j:])
def run(cmd,log,cwd='.',**extra):
    start=time.monotonic()
    with (out/log).open('w') as f:
        code=subprocess.call(cmd,cwd=cwd,stdout=f,stderr=subprocess.STDOUT,env={**os.environ,**extra})
    print(log,round(time.monotonic()-start,2),code,flush=True)
    print((out/log).read_text(errors='replace')[-680:],flush=True)
    return code
fail=False
base=None
for tag in ['serial1','parallel1','parallel2','serial2']:
    start=time.monotonic()
    for f in [Path('output/frontend-canvas-gates/result.json'),Path('output/e2e/responsive-report.html')]:
        f.unlink(missing_ok=True)
    if tag.startswith('serial'):
        codes=[run(['node','scripts/frontend-canvas-gates.mjs'],tag+'-canvas.log',CHROME_PATH=os.environ['CHROMIUM']),
               run(['npm','run','e2e:undo-depth'],tag+'-undo.log','rhwp-studio',VITE_PORT='7700'),
               run(['npm','run','e2e:responsive'],tag+'-responsive.log','rhwp-studio',VITE_PORT='7720')]
    else:
        codes=[run(['node','scripts/probe-9911.mjs'],tag+'.log')]
    elapsed=round(time.monotonic()-start,2)
    result=Path('output/frontend-canvas-gates/result.json')
    report=Path('output/e2e/responsive-report.html')
    if result.exists():
        data=json.loads(result.read_text())
        if base is None:base=data
        fail |= data!=base or len(data['checks'])!=3
        shutil.copy(result,out/(tag+'-canvas.json'))
    if report.exists():shutil.copy(report,out/(tag+'-responsive.html'))
    fail |= any(codes) or not report.exists() or not result.exists()
    print('MEASURE',tag,elapsed,codes,'evidence',result.exists(),report.exists(),flush=True)
if fail:raise SystemExit(1)

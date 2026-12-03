"""Package source by explicit allowlist; never includes user datasets or secrets."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]
FILES=['README.md','Dockerfile','compose.yaml','render.yaml','.dockerignore','.env.example','.gitignore',
       'requirements.txt','requirements-browser.txt','requirements-web.txt','requirements.lock',
       'scripy.py','scripy_ui.py','scripy.spec','start_scripy.bat','start_web.bat','requirements-dev.txt',
       'scripy_core.py','scripy_documents.py','scripy_security.py','THIRD_PARTY_NOTICES.md']
DIRECTORIES=['assets','scripy_server','web','deploy','tools','tests']
files=[ROOT/name for name in FILES]
for directory in DIRECTORIES:
    files.extend(path for path in (ROOT/directory).rglob('*') if path.is_file() and '__pycache__' not in path.parts and 'test-results' not in path.parts and path.suffix not in ('.pyc','.pyo'))
files=sorted(set(files))
if any(not path.is_file() for path in files):raise RuntimeError('A required release file is missing.')
manifest={str(path.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
destination=ROOT/'releases';destination.mkdir(exist_ok=True)
archive=destination/'scripy-web-5.0.0.zip'
with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as output:
    for path in files:
        info=zipfile.ZipInfo('scripy/'+path.relative_to(ROOT).as_posix(),date_time=(2026,12,2,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16;info.create_system=3
        output.writestr(info,path.read_bytes())
    info=zipfile.ZipInfo('scripy/SHA256SUMS.json',date_time=(2026,12,2,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16;info.create_system=3
    output.writestr(info,json.dumps(manifest,indent=2)+'\n')
checksum=hashlib.sha256(archive.read_bytes()).hexdigest()
(destination/(archive.name+'.sha256')).write_text(checksum+'  '+archive.name+'\n',encoding='utf-8')
print(f'{archive}\n{len(files)} files; {archive.stat().st_size:,} bytes\nSHA256 {checksum}')

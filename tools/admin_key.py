"""Create a local owner key without printing it or placing it in website assets."""
import os
from pathlib import Path
import secrets
import subprocess


def protect_key(path):
    if os.name != 'nt':
        path.chmod(0o600)
        return
    # LiteralPath is passed as data in the child environment, never shell code.
    script = """$ErrorActionPreference='Stop'
$identity=[Security.Principal.WindowsIdentity]::GetCurrent().User
$access=[Security.AccessControl.FileSecurity]::new()
$access.SetAccessRuleProtection($true,$false)
$access.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($identity,'FullControl','Allow'))
$access.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new([Security.Principal.SecurityIdentifier]::new('S-1-5-18'),'FullControl','Allow'))
[IO.File]::SetAccessControl($env:SCRIPY_KEY_PATH,$access)
"""
    powershell = Path(os.environ['SystemRoot'])/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    try:
        subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-Command',script],
            env={**os.environ,'SCRIPY_KEY_PATH':str(path.resolve())},check=True,capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,timeout=15)
    except (OSError,subprocess.SubprocessError) as error:
        raise RuntimeError('Could not restrict the owner-key file to the current Windows account. Fix its permissions before starting admin access.') from error


def ensure_key(database):
    path = Path(database).parent / 'admin.key'
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        descriptor = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:
        protect_key(path)
        return path
    with os.fdopen(descriptor,'w',encoding='utf-8') as file:
        file.write(secrets.token_urlsafe(48)+'\n')
    protect_key(path)
    return path


if __name__=='__main__':
    path=ensure_key(os.environ.get('SCRIPY_DATABASE','data/scripy.sqlite3'))
    print(f'Owner key file: {path.resolve()}\nKeep it private. Use its contents to sign in at /admin. The key is not printed in logs.')

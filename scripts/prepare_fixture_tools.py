"""Fetch checksum-verified official archives into the workspace (no global PATH edits)."""
import concurrent.futures
import hashlib
from pathlib import Path
import shutil
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2] / 'android-tools'
SPECS = [
    ('https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.20.1%2B1/OpenJDK17U-jdk_x64_windows_hotspot_17.0.20.1_1.zip',
     'sha256', 'e53a79c3c3d86865bd7e787903884331068e71321714ffd44f145785affc7cb0', ROOT / 'jdk-17'),
    ('https://downloads.gradle.org/distributions/gradle-8.11.1-bin.zip',
     'sha256', 'f397b287023acdba1e9f6fc5ea72d22dd63669d59ed4a289a29b1a76eee151c6', ROOT / 'gradle-8.11.1'),
    ('https://dl.google.com/android/repository/platform-35_r02.zip',
     'sha1', '0bb560a90a7a2cbd0dd8348224d518b638fe7949', ROOT / 'sdk/platforms/android-35'),
    ('https://dl.google.com/android/repository/build-tools_r35_windows.zip',
     'sha1', 'af059bb67cf7786f45ee0db85e2d24985df1b4b6', ROOT / 'sdk/build-tools/35.0.0'),
]

def install(spec):
    url, algorithm, checksum, dest = spec
    cache = ROOT / 'downloads'
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / url.rsplit('/', 1)[1]
    if not archive.exists() or hashlib.new(algorithm, archive.read_bytes()).hexdigest() != checksum:
        print('Downloading', url, flush=True)
        temporary = archive.with_suffix('.part')
        with urllib.request.urlopen(url, timeout=120) as source, temporary.open('wb') as output:
            shutil.copyfileobj(source, output)
        assert hashlib.new(algorithm, temporary.read_bytes()).hexdigest() == checksum, 'Checksum mismatch'
        temporary.replace(archive)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            # All three official archives have a single top-level directory.
            parts = Path(item.filename).parts
            if len(parts) < 2:
                continue
            target = dest.joinpath(*parts[1:]).resolve()
            if not target.is_relative_to(dest.resolve()):
                raise ValueError('Invalid archive path')
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as source, target.open('wb') as output:
                    shutil.copyfileobj(source, output)
    print('Verified and installed', dest, flush=True)

if __name__ == '__main__':
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(install, SPECS))
    if (ROOT / 'platform-tools').exists():
        shutil.copytree(ROOT / 'platform-tools', ROOT / 'sdk/platform-tools', dirs_exist_ok=True)

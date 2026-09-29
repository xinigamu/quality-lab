from dataclasses import dataclass, field
from pathlib import Path
import os


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv('DATABASE_URL', 'sqlite:///./data/platform.sqlite3'))
    storage: Path = field(default_factory=lambda: Path(os.getenv('STORAGE_DIR', './data')).resolve())
    admin_token: str = field(default_factory=lambda: os.getenv('ADMIN_TOKEN', ''))
    worker_token: str = field(default_factory=lambda: os.getenv('WORKER_TOKEN', ''))
    encryption_key: str = field(default_factory=lambda: os.getenv('ENCRYPTION_KEY', ''))
    demo: bool = field(default_factory=lambda: os.getenv('DEMO_MODE', '0') == '1')
    local: bool = field(default_factory=lambda: os.getenv('PLATFORM_MODE', 'team') == 'local')
    secure_cookie: bool = field(default_factory=lambda: os.getenv('COOKIE_SECURE', '0') == '1')
    lease_seconds: int = 90
    max_apk_bytes: int = 512 * 1024 * 1024
    max_artifact_bytes: int = 12 * 1024 * 1024

    def prepare(self):
        if not self.admin_token or not self.worker_token:
            raise RuntimeError('Set ADMIN_TOKEN and WORKER_TOKEN (at least 24 characters each).')
        if min(len(self.admin_token), len(self.worker_token)) < 24 or self.admin_token == self.worker_token:
            raise RuntimeError('Use distinct ADMIN_TOKEN and WORKER_TOKEN, each at least 24 characters.')
        if not (self.demo or self.local) and not self.database_url.startswith('postgresql'):
            raise RuntimeError('Team mode requires PostgreSQL; SQLite is for DEMO_MODE=1 only.')
        self.storage.mkdir(parents=True, exist_ok=True)
        if not self.encryption_key:
            if not (self.demo or self.local):
                raise RuntimeError('Team mode requires a stable Fernet ENCRYPTION_KEY.')
            from cryptography.fernet import Fernet
            key_path = self.storage / '.demo-key'
            if not key_path.exists():
                try:
                    with key_path.open('xb') as f:
                        f.write(Fernet.generate_key())
                except FileExistsError:
                    pass
            self.encryption_key = key_path.read_text().strip()

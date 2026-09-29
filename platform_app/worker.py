"""Run separately from the API: python -m platform_app.worker [--demo] [--once]."""
import argparse
import hashlib
import logging
import os
from pathlib import Path
import socket
import threading
import time
from contextlib import contextmanager
import httpx
from .device import AndroidDevice, discover
from .demo import DemoDevice
from .engine import execute, StopRun

log = logging.getLogger('quality-worker')


@contextmanager
def device_lock(folder, serial):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (hashlib.sha256(serial.encode()).hexdigest()+'.lock')
    with path.open('a+b') as handle:
        handle.seek(0)
        if handle.read(1) == b'':
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt': msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else: fcntl.flock(handle, fcntl.LOCK_UN)


class HttpSink:
    def __init__(self, client, run_id, token):
        self.client, self.base = client, f'/api/worker/runs/{run_id}'
        self.headers = {'X-Lease-Token':token}

    def post(self, suffix, **kwargs):
        response = self.client.post(self.base+suffix, headers=self.headers, **kwargs)
        response.raise_for_status()
        return response.json()

    def event(self, event):
        return self.post('/events',json=event)

    def artifact(self, sequence, kind, data):
        return self.post('/artifacts',data={'sequence':str(sequence),'kind':kind},files={'file':('evidence',data)})

    def result(self, result):
        return self.post('/results',json=result)


def run_claim(client, payload, workdir):
    run, token = payload['run'], payload['lease_token']
    snapshot = run['snapshot']
    sink = HttpSink(client,run['id'],token)
    stop, done = threading.Event(), threading.Event()
    reason = {'message':'', 'status':'interrupted'}

    def beat():
        while not done.wait(3):
            try:
                result = sink.post('/heartbeat')
                if result['cancel'] or result['deadline_expired']:
                    reason.update(message='Cancelled by operator' if result['cancel'] else 'Run time limit reached',
                                  status='cancelled' if result['cancel'] else 'interrupted')
                    stop.set()
                    return
            except Exception:
                reason.update(message='Worker heartbeat failed; device operations stopped',status='interrupted')
                stop.set()
                return

    def check():
        if stop.is_set(): raise StopRun(reason['message'])

    heartbeat = threading.Thread(target=beat,daemon=True)
    heartbeat.start()
    status, note = 'completed', ''
    try:
        with device_lock(workdir / 'locks',snapshot['device']['serial']):
            path = None
            if snapshot['device']['kind'] != 'demo' and snapshot['config'].get('installation_mode', 'apk') != 'installed':
                cache = workdir / 'apks'
                cache.mkdir(parents=True,exist_ok=True)
                expected = snapshot['version']['sha256']
                path = cache / (expected+'.apk')
                if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                    temporary = cache / (expected+f'.{run["id"]}.part')
                    try:
                        with client.stream('GET',sink.base+'/apk',headers=sink.headers) as response:
                            response.raise_for_status()
                            hasher = hashlib.sha256()
                            with temporary.open('wb') as out:
                                for chunk in response.iter_bytes(1024*1024):
                                    check()
                                    hasher.update(chunk)
                                    out.write(chunk)
                        if hasher.hexdigest() != expected: raise RuntimeError('APK hash mismatch')
                        temporary.replace(path)
                    finally:
                        temporary.unlink(missing_ok=True)
            check()
            cls = DemoDevice if snapshot['device']['kind'] == 'demo' else AndroidDevice
            device = cls(snapshot['device']['serial'],snapshot['version']['package'],snapshot['version']['version_name'])
            execute(snapshot,device,sink,payload['bindings'],check,path)
            check()
    except StopRun as exc:
        status, note = reason['status'], str(exc)
    except Exception as exc:
        status, note = 'failed', f'Worker execution failed ({type(exc).__name__})'
        log.error('Run %s stopped: %s',run['id'],type(exc).__name__)
    finally:
        done.set()
        heartbeat.join(timeout=35)
    try:
        sink.post('/finish',json={'status':status,'note':note})
    except httpx.HTTPError:
        log.error('Run %s final update rejected; retained evidence remains available. Check lease/quarantine.',run['id'])
    log.info('Run %s ended: %s',run['id'],status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',default=os.getenv('PLATFORM_URL','http://127.0.0.1:8000'))
    parser.add_argument('--id',default=os.getenv('WORKER_ID',socket.gethostname()))
    parser.add_argument('--workdir',type=Path,default=Path(os.getenv('WORKER_DATA_DIR','./data/worker')))
    parser.add_argument('--demo',action='store_true')
    parser.add_argument('--once',action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    logging.getLogger('httpx').setLevel(logging.WARNING)
    token = os.getenv('WORKER_TOKEN','')
    if len(token) < 24:
        parser.error('Set WORKER_TOKEN to the server worker credential')
    with httpx.Client(base_url=args.url,headers={'Authorization':'Bearer '+token},timeout=35,trust_env=False) as client:
        while True:
            try:
                devices = [{'serial':'demo-android-14','model':'Simulated Pixel / NOT REAL','android':'14','kind':'demo','online':True}] if args.demo else discover()
                client.post('/api/worker/register',json={'worker_id':args.id,'devices':devices}).raise_for_status()
                response = client.post('/api/worker/claim',json={'worker_id':args.id})
                response.raise_for_status()
                payload = response.json()
                if payload:
                    run_claim(client,payload,args.workdir.resolve())
                if args.once: break
                if not payload: time.sleep(3)
            except KeyboardInterrupt:
                break
            except Exception as exc:
                log.error('Worker connection/discovery error: %s',type(exc).__name__)
                if args.once: raise
                time.sleep(5)


if __name__ == '__main__':
    main()

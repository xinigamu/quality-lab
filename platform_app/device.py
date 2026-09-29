import io
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw
from .security import redact


class DeviceFailure(Exception):
    pass


class Blocked(Exception):
    pass


class AssertionFailure(Exception):
    pass


class Suspected(Exception):
    pass


def keyguard_showing(policy):
    """Read explicit lockscreen flags; secure=true alone does not mean locked."""
    flags = re.findall(r'\b(?:mShowingLockscreen|isStatusBarKeyguard)\s*=\s*(true|false)', policy)
    section = re.search(r'KeyguardServiceDelegate\s*\n((?:[ \t]+[^\n]*\n?)*)', policy)
    if section:
        flags += re.findall(r'\b(?:showing|mIsShowing)\s*=\s*(true|false)', section[1])
    return True if 'true' in flags else False if flags else None


def adb(serial, *args, timeout=25):
    executable = shutil.which('adb')
    if not executable:
        raise DeviceFailure('Android Platform Tools: adb missing from PATH')
    try:
        proc = subprocess.run([executable, '-s', serial, *args], capture_output=True, text=True, errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise DeviceFailure('ADB operation timed out') from exc
    if proc.returncode:
        raise DeviceFailure(proc.stderr.strip() or proc.stdout.strip() or 'ADB failed')
    return proc.stdout.strip()


def discover():
    path = shutil.which('adb')
    if not path:
        raise DeviceFailure('Install Android Platform Tools and add adb to PATH')
    proc = subprocess.run([path, 'devices'], capture_output=True, text=True, timeout=15)
    if proc.returncode:
        raise DeviceFailure(proc.stderr)
    devices = []
    for line in proc.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) == 2 and parts[1] == 'device':
            serial = parts[0]
            devices.append({'serial':serial, 'model':adb(serial,'shell','getprop','ro.product.model'),
                            'android':adb(serial,'shell','getprop','ro.build.version.release'), 'kind':'adb', 'online':True})
    return devices


def detect_runtime(logs, package):
    # Match exact process or its :subprocess suffix, not similarly named applications.
    process = re.compile(r'Process:\s*' + re.escape(package) + r'(?::[\w.]+)?\s*,')
    for block in re.split(r'(?=FATAL EXCEPTION:)', logs):
        if block.startswith('FATAL EXCEPTION:') and process.search(block):
            exception = next((l.strip() for l in block.splitlines() if re.search(r'(?:[\w.]+(?:Exception|Error))(?::|\s|$)', l) and 'FATAL EXCEPTION' not in l), 'Java exception')
            # Remove log prefix and volatile line numbers from the aggregation key.
            exception = re.sub(r'^.*?\b((?:java|android|kotlin|com)\.[\w.$]*(?:Exception|Error)).*$', r'\1', exception)
            frame = next((l[l.index('at '):].strip() for l in block.splitlines() if 'at '+package+'.' in l), '')
            frame = re.sub(r':\d+\)', ')', frame)
            return {'kind':'crash', 'rule':f'{exception}|{frame}'[:250], 'actual':f'应用崩溃：{exception}'}
    if re.search(r'ANR in\s+'+re.escape(package)+r'(?::[\w.]+)?(?=\s|$)', logs):
        return {'kind':'anr','rule':f'anr:{package}', 'actual':'系统日志记录目标应用 ANR'}
    return None


def mask_evidence(xml, screenshot, values):
    root = ET.fromstring(xml)
    painter = ImageDraw.Draw(screenshot)
    values = list(values)
    for node in root.iter():
        attrs = node.attrib
        sensitive = attrs.get('password') == 'true' or 'EditText' in attrs.get('class','') or any(
            value and value in attrs.get('text','') for value in values)
        if sensitive:
            bounds = list(map(int, re.findall(r'\d+', attrs.get('bounds',''))))
            if len(bounds) == 4:
                painter.rectangle(tuple(bounds), fill='#182135')
            attrs['text'] = '[REDACTED]'
        for key in list(attrs):
            attrs[key] = redact(attrs[key], values)
    buf = io.BytesIO()
    screenshot.save(buf, format='PNG')
    return ET.tostring(root, encoding='unicode'), buf.getvalue()


class AndroidDevice:
    def __init__(self, serial, package, version_name=''):
        import uiautomator2 as u2
        self.serial, self.package = serial, package
        try:
            adb(serial, 'get-state')
            self.ui = u2.connect(serial)
        except Exception as exc:
            raise DeviceFailure(str(exc)) from exc
        self.start_epoch = 0.0
        self.baseline = set()

    def prepare(self, apk_path, reset=False):
        self.check_ready()
        adb(self.serial, 'install', '-r', str(apk_path), timeout=120)
        if reset:
            adb(self.serial, 'shell', 'pm', 'clear', self.package)
        self.begin_observation()
        self.restart()

    def prepare_existing(self, version):
        """Validate the selected APK fingerprint without installing or clearing data."""
        self.check_ready()
        paths = adb(self.serial, 'shell', 'pm', 'path', self.package).splitlines()
        if len(paths) != 1 or not paths[0].startswith('package:'):
            raise Blocked('已安装应用缺失或为拆分 APK；本模式需要单 APK 指纹')
        path = paths[0][len('package:'):].strip()
        if not re.fullmatch(r'/[A-Za-z0-9_./=+~\-]+', path):
            raise Blocked('已安装 APK 路径格式异常')
        result = adb(self.serial, 'shell', 'sha256sum', path, timeout=60)
        actual = result.split()[0] if result.split() else ''
        if not re.fullmatch(r'[0-9a-fA-F]{64}', actual) or actual.lower() != version['sha256'].lower():
            raise Blocked('已安装 APK 与任务版本指纹不同；请重新导入当前 APK，不自动覆盖应用')
        self.begin_observation()
        self.restart()

    def check_ready(self):
        if adb(self.serial, 'get-state') != 'device':
            raise DeviceFailure('ADB 设备未就绪')
        if self.ui.info.get('screenOn') is False:
            raise Blocked('设备屏幕已关闭，请点亮并解锁后重新执行')
        policy = adb(self.serial, 'shell', 'dumpsys', 'window', 'policy')
        if keyguard_showing(policy) is True:
            raise Blocked('设备处于锁屏状态，请解锁后重新执行；未安装或清理待测应用')

    def begin_observation(self):
        self.start_epoch = float(adb(self.serial, 'shell', 'date', '+%s'))
        # A noisy OEM system can evict a crash from the combined last-2000 window
        # before screenshot collection finishes. Keep a separate crash window.
        self.crash_buffer_available = True
        self.baseline = set(self.read_log_window().splitlines())

    def read_log_window(self):
        streams = [adb(self.serial, 'logcat', '-d', '-v', 'epoch', '-t', '2000')]
        if getattr(self, 'crash_buffer_available', True):
            try:
                # Prefer the complete crash stack when both windows share only
                # its tail; deduplication must not move frames before FATAL.
                streams.insert(0, adb(self.serial, 'logcat', '-b', 'crash', '-d', '-v', 'epoch', '-t', '2000'))
            except DeviceFailure:
                # Some Android builds do not expose the crash buffer. Retain
                # normal logs; only explicit available evidence identifies bugs.
                self.crash_buffer_available = False
        # Deduplicate buffers and merge chronologically, preserving equal-time
        # stack-trace order. Baselines still exclude crashes from earlier cases.
        lines = list(dict.fromkeys('\n'.join(streams).splitlines()))
        def timestamp(line):
            match = re.match(r'\s*(\d+\.\d+)', line)
            return float(match[1]) if match else 0.0
        return '\n'.join(sorted(lines, key=timestamp))

    def restart(self):
        adb(self.serial, 'shell', 'am', 'force-stop', self.package)
        self.launch()

    def launch(self):
        # Resolve the actual launcher rather than using Monkey, whose launch may
        # silently leave another app foreground on recent OEM Android versions.
        resolved = adb(self.serial, 'shell', 'cmd', 'package', 'resolve-activity', '--brief',
                       '-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER', self.package)
        component = next((line.strip() for line in reversed(resolved.splitlines())
                          if re.fullmatch(re.escape(self.package) + r'/[\w.$]+', line.strip())), None)
        if not component:
            raise Blocked('待测应用没有可解析的启动 Activity')
        output = adb(self.serial, 'shell', 'am', 'start', '-W', '-n', component)
        if re.search(r'Error|Exception|Permission Denial', output, re.I):
            raise Blocked('系统未接受待测应用启动请求')

    def exists(self, selector, timeout=3):
        return self.object(selector).exists(timeout=timeout)

    def object(self, selector):
        mapping = {'resource_id':'resourceId','description':'description','class_name':'className','text':'text','instance':'instance'}
        return self.ui(**{mapping[k]:v for k,v in selector.items() if v is not None})

    def perform(self, step):
        action, selector, value, timeout = step['action'], step.get('selector'), step.get('value',''), step.get('timeout',3)
        if selector and action not in ('assert_exists','assert_absent','wait') and not self.exists(selector, timeout):
            if action == 'assert_text':
                raise AssertionFailure('预期控件不存在')
            raise Blocked('操作控件未找到；导航或前置状态未满足')
        if action == 'click': self.object(selector).click(timeout=timeout)
        elif action == 'input': self.object(selector).set_text(value, timeout=timeout)
        elif action == 'back': self.ui.press('back')
        elif action == 'home': self.ui.press('home')
        elif action == 'launch': self.launch()
        elif action == 'restart':
            self.check_ready()
            self.restart()
        elif action == 'rotate': self.ui.set_orientation(value)
        elif action == 'wait':
            if selector:
                if not self.exists(selector, timeout): raise Suspected('等待控件超时，需分析页面与脚本状态')
            else: time.sleep(timeout)
        elif action == 'assert_exists':
            if not self.exists(selector, timeout): raise AssertionFailure('预期控件不存在')
        elif action == 'assert_absent':
            if self.exists(selector, timeout): raise AssertionFailure('预期消失的控件仍然存在')
        elif action == 'assert_text':
            if self.object(selector).get_text() != value: raise AssertionFailure('控件文本与预期值不一致')
        else: raise DeviceFailure('Unsupported action')

    def xml(self):
        return self.ui.dump_hierarchy(compressed=False)

    def screenshot(self):
        return self.ui.screenshot()

    def logs(self):
        raw = self.read_log_window()
        lines = []
        for line in raw.splitlines():
            if line in self.baseline:
                continue
            match = re.match(r'\s*(\d+\.\d+)', line)
            if match and float(match[1]) >= self.start_epoch:
                lines.append(line)
        return '\n'.join(lines)

    def current_package(self):
        # Android 16 moves focus information to `window displays`. Never use
        # the last entry of `activity top`: it may be an unrelated background task.
        for section in ('displays', 'windows'):
            output = adb(self.serial, 'shell', 'dumpsys', 'window', section)
            matches = re.findall(r'mCurrentFocus=Window\{[^\n]*?\bu\d+\s+([\w.]+)/[^\s}]+', output)
            packages = set(matches)
            if len(packages) == 1:
                return packages.pop()
            if len(packages) > 1:
                return ''  # Ambiguous multi-display focus is not an app assertion.
        return ''

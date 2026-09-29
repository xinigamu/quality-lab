"""Explicit real-device acceptance for Xiaomi Calculator; never installs or clears app data.

Run from the repository root. Recording is optional and needs imageio-ffmpeg==0.6.0.
Each invocation creates a fresh project/batch. APKs and raw evidence stay in ignored data/.
"""
import argparse
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from PIL import Image, ImageDraw, ImageFont
from platform_app.device import AndroidDevice

PACKAGE = 'com.miui.calculator'
SCENARIOS = [
    ('CALC-ADD', '整数加法', '12+34=46', ['1','2','加','3','4','等于'], '= 46'),
    ('CALC-SUB', '整数减法', '98-23=75', ['9','8','减','2','3','等于'], '= 75'),
    ('CALC-MUL', '整数乘法', '7*8=56', ['7','乘','8','等于'], '= 56'),
    ('CALC-DIV', '整数除法', '81/9=9', ['8','1','除','9','等于'], '= 9'),
    ('CALC-DEC', '小数加法', '0.1+0.2=0.3', ['0','小数点','1','加','0','小数点','2','等于'], '= 0.3'),
    ('CALC-ORDER', '运算优先级', '2+3*4=14', ['2','加','3','乘','4','等于'], '= 14'),
    ('CALC-CHAIN', '连续计算', '5+5=10; *2=20', ['5','加','5','等于','乘','2','等于'], '= 20'),
    ('CALC-DELETE', '退格更正', '123 -> backspace -> 12; +1=13', ['1','2','3','退格','加','1','等于'], '= 13'),
]


def step(key):
    selector = {'resource_id': PACKAGE + ':id/digit_' + key} if key.isdigit() else {'description': key}
    return {'action':'click', 'selector':selector, 'timeout':3}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--apk', type=Path, required=True)
    parser.add_argument('--url', default='http://127.0.0.1:8000')
    parser.add_argument('--record', action='store_true')
    args = parser.parse_args()
    if not shutil.which('adb'):
        parser.error('Set Android Platform Tools on PATH')
    config = json.loads(Path('data/local-config.json').read_text(encoding='utf-8-sig'))
    output = Path('data/calculator') / time.strftime('%Y%m%d-%H%M%S')
    output.mkdir(parents=True)
    device = AndroidDevice(args.serial, PACKAGE)
    device.check_ready()
    # Only record after the selected app is foreground and the current expression is cleared.
    if device.current_package() != PACKAGE:
        raise RuntimeError('Open Xiaomi Calculator before executing this acceptance script')
    device.perform(step('清除'))
    with httpx.Client(base_url=args.url, headers={'Authorization':'Bearer '+config['admin_token']},
                      trust_env=False, timeout=60) as client:
        def request(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()
        devices = request('GET', '/api/devices')
        selected = next(d for d in devices if d['serial']==args.serial and d['kind']=='adb')
        project = request('POST', '/api/projects', json={'name':'小米计算器 · 真实应用验收 '+time.strftime('%m-%d %H:%M'),
            'description':'真实已安装应用；不重装、不清数据；8 条确定性数学断言；仅使用测试算式。'})
        with args.apk.open('rb') as apk:
            version = request('POST', f'/api/projects/{project["id"]}/versions', files={'file':('calculator.apk',apk)})
        assert version['package'] == PACKAGE
        cases = []
        for code, title, expected, keys, result in SCENARIOS:
            requirement = request('POST', f'/api/projects/{project["id"]}/requirements', json={
                'code':code,'title':title,'module':'基础数学运算','purpose':'真实安卓应用确定性功能验收',
                'expected':expected,'priority':'P1'})
            case = request('POST', f'/api/projects/{project["id"]}/cases', json={
                'requirement_id':requirement['id'],'title':title,'preconditions':[{'description':'清除'}],
                'steps':[step('清除'), *[step(k) for k in keys],
                    {'action':'assert_text','selector':{'resource_id':PACKAGE+':id/result'},'value':result,'timeout':3}]})
            cases.append(case)
        suite = request('POST', f'/api/projects/{project["id"]}/suites', json={
            'name':'计算器真实业务验收 · 8 项','description':'保留原数据；每条用例只清空当前算式',
            'case_ids':[case['id'] for case in cases]})
        batch = request('POST', f'/api/projects/{project["id"]}/run-batches', json={
            'name':'小米计算器 '+version['version_name']+' 真机测试','suite_id':suite['id'],
            'execution':{'version_id':version['id'],'device_ids':[selected['id']],
                'installation_mode':'installed','reset_app':False,'explore_steps':0,
                'timeout_seconds':600,'environment':'实际已安装计算器；仅测试算式；保留应用数据'}})
        checkpoint = {'project_id':project['id'],'suite_id':suite['id'],'batch_id':batch['batch']['id'],
                      'version':version,'output':str(output.resolve())}
        (output/'checkpoint.json').write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2),encoding='utf-8')
        Path('data/calculator-latest.json').write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'project_id':project['id'],'batch_id':batch['batch']['id'],'run_id':batch['runs'][0]['run']['id']}),flush=True)
        recorder = Recorder(output, device, cases, version['version_name']) if args.record else None
        started = time.monotonic()
        while time.monotonic()-started < 660:
            batch = request('GET', f'/api/run-batches/{checkpoint["batch_id"]}')
            if recorder:
                recorder.sample(batch)
            if batch['summary']['terminal']:
                break
            time.sleep(0.5 if recorder else 2)
        (output/'batch.json').write_text(json.dumps(batch,ensure_ascii=False,indent=2),encoding='utf-8')
        for extension in ['html','csv']:
            response = client.get(f'/api/run-batches/{checkpoint["batch_id"]}/report.{extension}')
            response.raise_for_status()
            (output/f'report.{extension}').write_bytes(response.content)
        if recorder:
            recorder.finish()
        print(json.dumps({'summary':batch['summary'],'results':batch['runs'][0]['results'],'output':str(output.resolve())},ensure_ascii=False),flush=True)


class Recorder:
    """Independent live screen sampling, not a slideshow of engine evidence.

    Variable frame durations preserve elapsed time. Unknown/non-target focus is a blank
    frame. Crop excludes status/notification header and navigation bar. Inspect before release.
    """
    def __init__(self, output, device, cases, version):
        import imageio_ffmpeg
        self.ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        self.output, self.device, self.cases, self.version = output, device, cases, version
        self.frames = output/'frames'
        self.frames.mkdir()
        self.records = []
        self.start = time.monotonic()
        font = Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/msyh.ttc'
        self.font = ImageFont.truetype(str(font),23)
        self.small = ImageFont.truetype(str(font),18)

    def sample(self, batch):
        elapsed = time.monotonic()-self.start
        image = None
        try:
            if self.device.current_package() == PACKAGE:
                raw = subprocess.run([shutil.which('adb'),'-s',self.device.serial,'exec-out','screencap','-p'],
                                     capture_output=True,check=True,timeout=10).stdout
                if self.device.current_package() == PACKAGE:
                    image = Image.open(io.BytesIO(raw)).convert('RGB')
        except Exception:
            pass
        canvas = Image.new('RGB',(1280,900),'#101828')
        draw = ImageDraw.Draw(canvas)
        draw.text((30,25),'Quality Lab | 小米计算器真实测试',font=self.font,fill='white')
        draw.text((30,65),f'版本 {self.version}  /  已安装应用模式',font=self.small,fill='#b9c6de')
        draw.text((30,96),f'BATCH-{batch["batch"]["id"]}  /  采集时刻 {elapsed:.1f}s',font=self.small,fill='#b9c6de')
        draw.text((30,134),'独立低帧率实录；保留实际时间间隔',font=self.small,fill='#b9c6de')
        draw.text((30,164),'状态栏/顶部通知区域已裁除；非目标前台留黑',font=self.small,fill='#b9c6de')
        results = {r['case_key']:r for r in batch['runs'][0]['results']}
        labels = {'passed':'通过','product_error':'产品异常','blocked':'受阻','execution_error':'执行异常','suspected':'疑似'}
        for index, case in enumerate(self.cases):
            result = results.get(str(case['id']))
            label = labels.get(result['status'],result['status']) if result else '等待结果'
            color = '#63ddb5' if result and result['status']=='passed' else '#ffcb75'
            draw.text((30,235+index*60),f'{index+1}. {case["title"]}  [{label}]',font=self.font,fill=color)
            draw.text((30,264+index*60),SCENARIOS[index][2],font=self.small,fill='#b9c6de')
        draw.text((30,775),f'平台业务通过率：{batch["summary"]["pass_rate"]}%',font=self.font,fill='white')
        draw.text((30,817),'未重装 / 未清应用数据 / 未打开历史记录',font=self.small,fill='#b9c6de')
        visible = image is not None
        if visible:
            width,height = image.size
            image = image.crop((0,int(height*0.24),width,int(height*0.93)))
            image.thumbnail((650,820))
            canvas.paste(image,(620+(650-image.width)//2,40+(820-image.height)//2))
        else:
            draw.text((710,420),'目标应用不在前台 / 暂停画面',font=self.small,fill='#b9c6de')
        filename = f'{len(self.records):05d}.png'
        canvas.save(self.frames/filename)
        self.records.append({'file':filename,'elapsed':elapsed,'target_visible':visible})

    def finish(self):
        (self.output/'capture-index.json').write_text(json.dumps(self.records,indent=2),encoding='utf-8')
        lines = []
        for index, record in enumerate(self.records):
            lines += [f"file 'frames/{record['file']}'",f"duration {self.records[index+1]['elapsed']-record['elapsed'] if index+1<len(self.records) else 3:.3f}"]
        lines.append(f"file 'frames/{self.records[-1]['file']}'")
        manifest = self.output/'frames.txt'
        manifest.write_text('\n'.join(lines),encoding='utf-8')
        subprocess.run([self.ffmpeg,'-y','-f','concat','-safe','0','-i',str(manifest),
            '-vsync','vfr','-c:v','libx264','-crf','24','-pix_fmt','yuv420p','-movflags','+faststart',
            str(self.output/'calculator-live.mp4')],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True)


if __name__ == '__main__':
    main()

"""Explicit mDays 1.3.0 acceptance on a selected real device.

Creates only uniquely named QL test events, keeps installed app data, and never taps
advertisements. Each CRUD case prepares and deletes its own event. The independent
low-frame-rate recorder masks private screens and the lower advertising region.
Every visible sample still requires visual review before publication.
"""
import argparse
import io
import json
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from PIL import Image, ImageDraw, ImageFont
from platform_app.device import AndroidDevice, adb

PACKAGE = 'com.wtkj.app.counter'


def step(action, text=None, value='', **selector):
    result = {'action': action, 'timeout': 5, 'value': value}
    if text is not None:
        selector['text'] = text
    if selector:
        result['selector'] = selector
    return result


def scenarios(prefix, device_date):
    home = [step('wait', 'mDays · 首页')]
    def create(name):
        return home + [step('assert_absent', name),
            step('click', class_name='android.widget.Button', instance=2),
            step('wait', '新增事件'),
            step('input', value=name, class_name='android.widget.EditText'),
            step('back'), step('click', '保存'), step('restart'),
            *home, step('assert_exists', name)]
    def edit(name):
        return [step('click', name), step('wait', 'mDays · '+name),
            step('click', class_name='android.widget.Button', instance=1),
            step('wait', '编辑事件'),
            step('assert_text', value=name, class_name='android.widget.EditText')]
    def delete_from_edit(name):
        return [step('assert_text', value=name, class_name='android.widget.EditText'),
            step('click', '删除'), step('wait', '删除事件'), step('click', '确定'),
            step('restart'), *home, step('assert_absent', name)]
    today, rename, cancel = [prefix+x for x in ['-今日', '-编辑', '-取消删除']]
    edited = rename+'-已修改'
    return [
        ('MD-HOME', '启动与首页', '重启后显示 mDays 首页', home+[step('assert_exists', 'mDays · 首页')]),
        ('MD-CATEGORY', '分类统计页面', '分类页显示分类统计和日期计算器入口', home+[
            step('click', '分类'), step('wait', '分类统计'), step('assert_exists', '日期计算器')]),
        ('MD-CALENDAR', '日历当日页面', '显示设备当前月份和倒数日历入口', home+[
            step('click', '日历'), step('wait', device_date[:7].replace('-', '年')+'月'),
            step('assert_exists', '倒数日历')]),
        ('MD-CREATE', '新增今日事件与重启保留', '新增事项在重启后保留，详情为今天；清理后消失',
            create(today)+[step('click', today), step('wait', 'mDays · '+today),
                step('assert_exists', '今天'), step('back')]+edit(today)+delete_from_edit(today)),
        ('MD-EDIT', '编辑标题与重启保留', '重命名在重启后保留，旧名称消失；清理后新名称消失',
            create(rename)+edit(rename)+[
                step('input', value=edited, class_name='android.widget.EditText'),
                step('back'), step('click', '保存'), step('restart'), *home,
                step('assert_exists', edited), step('assert_absent', rename)]+edit(edited)+delete_from_edit(edited)),
        ('MD-DELETE', '取消删除与确认删除', '取消删除保留事项；确认删除并重启后事项消失',
            create(cancel)+edit(cancel)+[
                step('click', '删除'), step('wait', '删除事件'), step('click', '取消'),
                step('assert_text', value=cancel, class_name='android.widget.EditText'),
                step('restart'), *home, step('assert_exists', cancel)]+edit(cancel)+delete_from_edit(cancel)),
    ]


def app_texts(xml):
    return [n.get('text') for n in ET.fromstring(xml).iter('node')
            if n.get('package') == PACKAGE and n.get('text')]


class Recorder:
    def __init__(self, output, device, cases):
        import imageio_ffmpeg
        self.ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        self.output, self.device, self.cases = output, device, cases
        self.frames = output/'frames'
        self.frames.mkdir()
        self.records = []
        self.start = time.monotonic()
        self.font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 24)
        self.small = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 18)

    def sample(self, batch):
        elapsed = time.monotonic()-self.start
        shot, reason = None, '未采集 / 非目标应用前台'
        try:
            if self.device.current_package() == PACKAGE:
                xml = self.device.xml()
                texts = app_texts(xml)
                # Best-effort allowlist; custom-drawn advertisements may lack XML
                # identifiers. Always mask the lower region and review before release.
                nodes = list(ET.fromstring(xml).iter('node'))
                ad = any('anythink' in n.get('resource-id','') for n in nodes) or any(
                    word in ' '.join(texts) for word in ['立即下载', '点击查看详情', '广告'])
                own = any('QL测试-' in t for t in texts)
                form = '新增事件' in texts or '编辑事件' in texts
                home = 'mDays · 首页' in texts
                if not ad and not home and (own or form):
                    raw = subprocess.run([shutil.which('adb'), '-s', self.device.serial, 'exec-out', 'screencap', '-p'],
                                         capture_output=True, check=True, timeout=10).stdout
                    # Avoid recording frames crossing a navigation/advertisement change.
                    if self.device.current_package() == PACKAGE and app_texts(self.device.xml()) == texts:
                        image = Image.open(io.BytesIO(raw)).convert('RGB')
                        w,h = image.size
                        shot = image.crop((0, int(h*.12), w, int(h*.90)))
                        reason = '仅测试事项区域；顶部与导航栏已裁除'
                else:
                    reason = '首页/个人事项/广告区域暂停采集'
        except Exception:
            reason = '页面切换或采集异常，保留黑屏'
        canvas = Image.new('RGB', (1280,1000), '#101828')
        draw = ImageDraw.Draw(canvas)
        draw.text((28,25), 'Quality Lab | mDays 1.3.0 真机验收', font=self.font, fill='white')
        draw.text((28,68), f'BATCH-{batch["batch"]["id"]}  /  实际采样 {elapsed:.1f}s',font=self.small,fill='#b9c6de')
        draw.text((28,100), '独立低帧率手机实录 + 实际平台结果面板',font=self.small,fill='#b9c6de')
        draw.text((28,132), '非网页录屏；黑屏为主动隐私遮挡',font=self.small,fill='#b9c6de')
        results = {r['case_key']:r for r in batch['runs'][0]['results']}
        labels = {'passed':'通过','blocked':'受阻','product_error':'产品异常','execution_error':'执行异常','suspected':'疑似'}
        for i, case in enumerate(self.cases):
            r = results.get(str(case['id']))
            label = labels.get(r['status'],r['status']) if r else '等待结果'
            draw.text((28,220+i*78),case['title'],font=self.font,fill='white')
            draw.text((28,255+i*78),'['+label+']',font=self.small,fill='#63ddb5' if r and r['status']=='passed' else '#ffcb75')
        draw.text((28,750),f'通过率 {batch["summary"]["pass_rate"]}% / 未完成 {batch["summary"]["unfinished"]}',font=self.font,fill='white')
        draw.text((28,810),'未重装 / 未清应用数据 / 未点击广告',font=self.small,fill='#b9c6de')
        if shot:
            shot.thumbnail((630,860))
            canvas.paste(shot,(625+(630-shot.width)//2,75+(860-shot.height)//2))
            draw.rectangle((625,600,1255,935),fill='#101828')
            draw.text((680,740),'下部区域遮挡（含可能的广告）',font=self.small,fill='#b9c6de')
            reason = '真实采样：顶部裁除，下部区域遮挡'
        else:
            draw.text((665,440),'隐私保护：本采样画面留黑',font=self.font,fill='#b9c6de')
        draw.text((645,951),reason,font=self.small,fill='#b9c6de')
        filename = f'{len(self.records):05d}.png'
        canvas.save(self.frames/filename)
        self.records.append({'file':filename,'elapsed':elapsed,'visible':shot is not None,'reason':reason})

    def finish(self):
        (self.output/'capture-index.json').write_text(json.dumps(self.records,ensure_ascii=False,indent=2),encoding='utf-8')
        lines = []
        for i,r in enumerate(self.records):
            seconds = self.records[i+1]['elapsed']-r['elapsed'] if i+1<len(self.records) else 3
            lines += [f"file 'frames/{r['file']}'",f'duration {seconds:.3f}']
        lines.append(f"file 'frames/{self.records[-1]['file']}'")
        (self.output/'frames.txt').write_text('\n'.join(lines),encoding='utf-8')
        subprocess.run([self.ffmpeg,'-y','-f','concat','-safe','0','-i',str(self.output/'frames.txt'),
            '-vsync','vfr','-c:v','libx264','-crf','24','-pix_fmt','yuv420p','-movflags','+faststart',
            str(self.output/'mdays-live.mp4')],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial',required=True)
    parser.add_argument('--apk',type=Path,required=True)
    parser.add_argument('--record',action='store_true')
    args=parser.parse_args()
    if not shutil.which('adb'):
        parser.error('Set Android Platform Tools on PATH')
    output=Path('data/mdays')/time.strftime('%Y%m%d-%H%M%S');output.mkdir(parents=True)
    d=AndroidDevice(args.serial,PACKAGE);d.check_ready()
    # Explicit user invocation only; no automatic startup jobs.
    d.restart();d.perform(step('wait','mDays · 首页'))
    baseline=app_texts(d.xml())
    (output/'baseline-private.json').write_text(json.dumps(baseline,ensure_ascii=False),encoding='utf-8')
    device_date=adb(args.serial,'shell','date','+%Y-%m-%d')
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',device_date):
        raise RuntimeError('Device date unreadable')
    prefix='QL测试-'+uuid.uuid4().hex[:6]
    definitions=scenarios(prefix,device_date)
    cfg=json.loads(Path('data/local-config.json').read_text(encoding='utf-8-sig'))
    with httpx.Client(base_url='http://127.0.0.1:8000',headers={'Authorization':'Bearer '+cfg['admin_token']},trust_env=False,timeout=60) as c:
        def request(method,path,**kw):
            r=c.request(method,path,**kw);r.raise_for_status();return r.json()
        device=next(x for x in request('GET','/api/devices') if x['serial']==args.serial and x['kind']=='adb')
        p=request('POST','/api/projects',json={'name':'mDays · 真实应用验收 '+time.strftime('%m-%d %H:%M'),'description':'仅操作独立 QL 测试事项；保留原数据；广告不点击。'})
        with args.apk.open('rb') as f:
            v=request('POST',f'/api/projects/{p["id"]}/versions',files={'file':('mdays.apk',f)})
        if v['package']!=PACKAGE or v['version_name']!='1.3.0':
            raise RuntimeError('These selectors were inspected only on mDays 1.3.0')
        cases=[]
        for code,title,expected,steps in definitions:
            req=request('POST',f'/api/projects/{p["id"]}/requirements',json={'code':code,'title':title,'expected':expected,'module':'真实事项管理','priority':'P1'})
            cases.append(request('POST',f'/api/projects/{p["id"]}/cases',json={'requirement_id':req['id'],'title':title,'steps':steps,'test_data':'每条 CRUD 用例独立创建并清理 '+prefix+' 前缀事项；只保留原有数据。'}))
        suite=request('POST',f'/api/projects/{p["id"]}/suites',json={'name':'mDays 六项真机验收','case_ids':[x['id'] for x in cases]})
        batch=request('POST',f'/api/projects/{p["id"]}/run-batches',json={'name':'mDays 1.3.0 真实应用测试','suite_id':suite['id'],'execution':{'version_id':v['id'],'device_ids':[device['id']],'installation_mode':'installed','reset_app':False,'explore_steps':0,'timeout_seconds':1200,'environment':'mDays 1.3.0；设备日期 '+device_date+'；保留数据；广告保持启用','forbidden_texts':['支付','购买','删除账号','立即下载','点击查看详情','分享']}})
        checkpoint={'project_id':p['id'],'suite_id':suite['id'],'batch_id':batch['batch']['id'],'run_id':batch['runs'][0]['run']['id'],'prefix':prefix,'device_date':device_date,'version':v,'output':str(output.resolve())}
        (output/'checkpoint.json').write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2),encoding='utf-8')
        Path('data/mdays-latest.json').write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({k:checkpoint[k] for k in ['project_id','batch_id','run_id','prefix','output']},ensure_ascii=False),flush=True)
        recorder=Recorder(output,d,cases) if args.record else None
        started=time.monotonic()
        while time.monotonic()-started<1260:
            batch=request('GET',f'/api/run-batches/{checkpoint["batch_id"]}')
            if recorder:recorder.sample(batch)
            if batch['summary']['terminal']:break
            time.sleep(.5 if recorder else 2)
        (output/'batch.json').write_text(json.dumps(batch,ensure_ascii=False,indent=2),encoding='utf-8')
        for ext in ['html','csv']:
            r=c.get(f'/api/run-batches/{checkpoint["batch_id"]}/report.{ext}');r.raise_for_status();(output/f'report.{ext}').write_bytes(r.content)
        if recorder:recorder.finish()
        if batch['summary']['terminal']:
            # Read only after the worker stops; no parallel mutations or hidden retries.
            d.restart();d.perform(step('wait','mDays · 首页'))
            after=app_texts(d.xml());leftovers=[t for t in after if prefix in t]
            check={'home_texts_unchanged':after==baseline,'test_events_remaining':leftovers}
            (output/'preservation.json').write_text(json.dumps(check,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(check,ensure_ascii=False),flush=True)
        print(json.dumps({'summary':batch['summary'],'results':batch['runs'][0]['results']},ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()

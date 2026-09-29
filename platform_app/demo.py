"""Explicitly simulated device. No APK or physical device result is fabricated."""
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw
from sqlalchemy import select
from .models import Project, Version, Requirement, Case
from .device import AssertionFailure, Blocked, DeviceFailure

PACKAGE = 'org.example.qualitylab'


def seed(db, user):
    existing = db.scalar(select(Project).where(Project.name == '示例 · 便签应用（模拟设备）'))
    if existing:
        return {'project_id':existing.id, 'message':'Existing simulated dataset'}
    project = Project(name='示例 · 便签应用（模拟设备）', description='模拟验收数据：不是实际 APK 或真机测试结果。v1 含保存和崩溃缺陷，v2 修复。')
    db.add(project)
    db.flush()
    for name in ('1.0-buggy', '2.0-fixed'):
        db.add(Version(project_id=project.id, package=PACKAGE, version_name=name, version_code='1' if name.startswith('1') else '2',
                       sha256='demo-'+name, path='', filename='SIMULATED-NO-APK', kind='demo'))
    fixtures = [
        ('REQ-001', '首页正常显示', [], [{'action':'assert_exists','selector':{'text':'My notes'}}], '首页出现 My notes'),
        ('REQ-002', '保存便签后显示成功提示', [], [{'action':'click','selector':{'resource_id':PACKAGE+':id/add'}},
            {'action':'input','selector':{'resource_id':PACKAGE+':id/input'},'value':'Test note'},
            {'action':'click','selector':{'resource_id':PACKAGE+':id/save'}},
            {'action':'assert_exists','selector':{'text':'Saved'}}], '出现 Saved 提示'),
        ('REQ-003', '详情页保持运行', [], [{'action':'click','selector':{'resource_id':PACKAGE+':id/details'}},
            {'action':'assert_exists','selector':{'text':'Details'}}], '详情页正常显示且无崩溃'),
        ('REQ-004', '登录前置条件检查', [{'text':'Signed in'}], [{'action':'assert_exists','selector':{'text':'My notes'}}], '登录后进入首页'),
        ('REQ-005', '设备异常分类验收', [], [{'action':'click','selector':{'resource_id':'demo.disconnect'}},
            {'action':'assert_exists','selector':{'text':'My notes'}}], '断连应归为执行异常而非产品 Bug'),
    ]
    for code,title,pre,steps,expected in fixtures:
        req = Requirement(project_id=project.id, code=code, title=title, expected=expected, module='便签')
        db.add(req)
        db.flush()
        db.add(Case(project_id=project.id, requirement_id=req.id, title=title,
                    spec={'preconditions':pre, 'steps':steps, 'test_data':'模拟数据', 'android_versions':[]}))
    return {'project_id':project.id, 'message':'Seeded simulated dataset; run a demo worker to execute'}


class DemoDevice:
    def __init__(self, serial, package=PACKAGE, version_name='1.0-buggy'):
        self.package, self.fixed, self.page = package, version_name.startswith('2'), 'home'
        self.crashed, self.value = False, ''

    def prepare(self, apk_path=None, reset=False):
        self.restart()

    def begin_observation(self):
        self.crashed = False

    def restart(self):
        self.page, self.crashed = 'home', False

    def nodes(self):
        if self.page == 'home':
            return [('title','My notes',False),('add','New note',True),('details','Details',True)]
        if self.page == 'edit':
            return [('input',self.value,False),('save','Save',True)]
        return [('title','Saved' if self.page == 'saved' else 'Details',False)]

    def matching_nodes(self, selector):
        matches = [(key,text,clickable) for key,text,clickable in self.nodes() if all(
            {'resource_id':self.package+':id/'+key,'text':text,'description':'','class_name':'android.widget.EditText' if key=='input' else 'android.widget.TextView'}.get(k)==v
            for k,v in selector.items() if v is not None and k != 'instance')]
        index = selector.get('instance') or 0
        return matches[index:index+1]

    def exists(self, selector, timeout=3):
        return bool(self.matching_nodes(selector))

    def perform(self, step):
        action, sel = step['action'], step.get('selector') or {}
        matches = self.matching_nodes(sel)
        rid = matches[0][0] if matches else ''
        if sel.get('resource_id') == 'demo.disconnect':
            raise DeviceFailure('SIMULATED: USB device disconnected')
        if action.startswith('assert_'):
            exists = self.exists(sel)
            if (action in ('assert_exists','assert_text') and not exists) or (action == 'assert_absent' and exists):
                raise AssertionFailure('模拟设备：实际页面不符合断言')
            if action == 'assert_text':
                text = matches[0][1]
                if text != step.get('value'): raise AssertionFailure('模拟设备：文本与预期值不一致')
        elif action == 'restart':
            self.restart()
        elif action in ('back','launch','home'):
            self.page = 'home'
        elif action == 'input':
            if not self.exists(sel): raise Blocked('输入控件未找到')
            self.value = step.get('value','')
        elif action == 'click':
            if not self.exists(sel): raise Blocked('操作控件未找到')
            if rid == 'add' or sel.get('text') == 'New note': self.page = 'edit'
            elif rid == 'save' or sel.get('text') == 'Save': self.page = 'saved' if self.fixed else 'home'
            elif rid == 'details' or sel.get('text') == 'Details':
                self.page, self.crashed = ('details',False) if self.fixed else ('home',True)

    def xml(self):
        root = ET.Element('hierarchy')
        for i,(key,text,clickable) in enumerate(self.nodes()):
            ET.SubElement(root,'node',{'package':self.package,'resource-id':self.package+':id/'+key,'text':text,
                'class':'android.widget.EditText' if key=='input' else 'android.widget.TextView',
                'clickable':str(clickable).lower(),'enabled':'true','bounds':f'[20,{100+i*95}][340,{175+i*95}]'})
        return ET.tostring(root,encoding='unicode')

    def screenshot(self):
        image = Image.new('RGB',(360,640),'#f1f4f9')
        draw = ImageDraw.Draw(image)
        draw.rectangle((0,0,360,65),fill='#152238')
        draw.text((20,25),'SIMULATED ANDROID / NOT A REAL APK',fill='white')
        for i,(_,text,_) in enumerate(self.nodes()):
            draw.rounded_rectangle((20,100+i*95,340,175+i*95),radius=10,fill='white',outline='#d5dbe5')
            draw.text((35,127+i*95),text,fill='#24324b')
        return image

    def logs(self):
        if self.crashed:
            return f'FATAL EXCEPTION: main\nProcess: {self.package}, PID: 1234\njava.lang.IllegalStateException: detail missing\n at {self.package}.MainActivity.details(MainActivity.java:42)'
        return 'SIMULATED: no runtime crash observed'

    def current_package(self):
        return self.package

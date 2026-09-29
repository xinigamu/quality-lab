TEMPLATES = [
    dict(code='INSTALL-001',module='安装启动',title='安装后正常进入首页',purpose='验证初次安装及冷启动的基础可用性',expected='安装成功，指定首页元素可见，目标应用无崩溃',priority='P0'),
    dict(code='FUNCTION-001',module='业务功能',title='关键业务操作后结果正确',purpose='验证登录、搜索或保存等关键业务路径',expected='填写具体的可观察结果，例如保存后列表出现新增记录',priority='P1'),
    dict(code='INPUT-001',module='输入校验',title='空值与异常输入获得明确提示',purpose='检查空值、超长内容、特殊字符及重复提交',expected='输入不满足规则时出现明确提示，且未产生错误业务数据',priority='P1'),
    dict(code='PERMISSION-001',module='权限处理',title='拒绝相机权限后正常返回首页',purpose='验证用户拒绝权限后的流程完整性',expected='显示权限提示，返回后首页可见且应用保持运行',priority='P1'),
    dict(code='LIFECYCLE-001',module='生命周期',title='前后台切换后保持预期状态',purpose='验证应用切换、旋转与重启时的状态恢复',expected='返回应用后会话和指定业务数据符合约定，无重复提交',priority='P1'),
    dict(code='COMPAT-001',module='基础兼容',title='核心流程在目标安卓设备上通过',purpose='在选定机型与安卓版本组合上执行相同业务用例',expected='各适用设备均能完成指定业务断言，差异独立记录',priority='P1'),
    dict(code='STABILITY-001',module='稳定性',title='探索预算内无目标应用运行异常',purpose='通过页面遍历扩大运行路径覆盖',expected='预算内未观察到目标进程 Java 崩溃或系统 ANR；不代表业务覆盖完整',priority='P1'),
]

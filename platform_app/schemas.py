from typing import Literal
from pydantic import BaseModel, Field, model_validator


class Selector(BaseModel):
    text: str | None = Field(None, max_length=500)
    resource_id: str | None = Field(None, max_length=300)
    description: str | None = Field(None, max_length=500)
    class_name: str | None = Field(None, max_length=300)
    instance: int | None = Field(None, ge=0, le=99, strict=True)

    @model_validator(mode='after')
    def not_empty(self):
        if not any((self.text, self.resource_id, self.description, self.class_name)):
            raise ValueError('A selector must contain a nonempty field')
        return self


class Step(BaseModel):
    action: Literal['click', 'input', 'back', 'home', 'launch', 'restart', 'rotate', 'wait', 'assert_exists', 'assert_absent', 'assert_text']
    selector: Selector | None = None
    value: str = Field('', max_length=2000)
    timeout: float = Field(3, ge=0.1, le=20)
    context: Literal['app', 'permission_dialog'] = 'app'

    @model_validator(mode='after')
    def check(self):
        if self.action in ('click', 'input', 'assert_exists', 'assert_absent', 'assert_text') and self.selector is None:
            raise ValueError('This step requires a selector')
        if self.action == 'rotate' and self.value not in ('left', 'natural'):
            raise ValueError('Rotation must be left or natural')
        return self


class RequirementInput(BaseModel):
    code: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=250)
    module: str = Field('通用', max_length=100)
    purpose: str = Field('', max_length=4000)
    expected: str = Field(min_length=1, max_length=4000)
    priority: Literal['P0', 'P1', 'P2', 'P3'] = 'P1'


class CaseInput(BaseModel):
    requirement_id: int
    title: str = Field(min_length=1, max_length=250)
    preconditions: list[Selector] = Field(default_factory=list, max_length=20)
    steps: list[Step] = Field(min_length=1, max_length=100)
    test_data: str = Field('', max_length=2000)
    android_versions: list[str] = Field(default_factory=list, max_length=30)

    @model_validator(mode='after')
    def final_assertion(self):
        if not self.steps[-1].action.startswith('assert_'):
            raise ValueError('The last step must be an explicit assertion')
        return self


class RunInput(BaseModel):
    version_id: int
    device_ids: list[int] = Field(min_length=1, max_length=30)
    case_ids: list[int] = Field(default_factory=list, max_length=200)
    credential_id: int | None = None
    environment: str = Field('测试环境', max_length=500)
    reset_app: bool = False
    installation_mode: Literal['apk', 'installed'] = 'apk'
    seed: int = Field(42, ge=0, le=2147483647)
    algorithm: Literal['random', 'dfs', 'bfs'] = 'dfs'
    explore_steps: int = Field(0, ge=0, le=2000)
    timeout_seconds: int = Field(600, ge=10, le=7200)
    forbidden_texts: list[str] = Field(default_factory=lambda: ['支付', '购买', '删除账号', 'Pay', 'Purchase'], max_length=100)

    @model_validator(mode='after')
    def installed_keeps_data(self):
        if self.installation_mode == 'installed' and self.reset_app:
            raise ValueError('Installed-app mode forbids clearing application data')
        return self

    @model_validator(mode='after')
    def work_exists(self):
        if not self.case_ids and self.explore_steps == 0:
            raise ValueError('Select cases or set explore_steps above zero')
        self.device_ids = list(dict.fromkeys(self.device_ids))
        self.case_ids = list(dict.fromkeys(self.case_ids))
        return self


class EventInput(BaseModel):
    sequence: int = Field(ge=0)
    case_key: str = Field(max_length=80)
    action: dict
    state_hash: str = Field('', max_length=64)
    message: str = Field('', max_length=4000)


class ResultInput(BaseModel):
    case_key: str = Field(max_length=80)
    status: Literal['passed', 'product_error', 'execution_error', 'blocked', 'not_applicable', 'suspected']
    actual: str = Field(max_length=12000)
    expected: str = Field('', max_length=4000)
    rule: str = Field('', max_length=250)
    kind: Literal['assertion', 'crash', 'anr', 'runtime'] = 'assertion'


class DeviceInput(BaseModel):
    serial: str = Field(min_length=1, max_length=160, pattern=r'^[\w.:-]+$')
    model: str = Field(max_length=120)
    android: str = Field(max_length=40)
    kind: Literal['adb', 'demo'] = 'adb'
    online: bool = True


class RegisterInput(BaseModel):
    worker_id: str = Field(min_length=1, max_length=120, pattern=r'^[\w.-]+$')
    devices: list[DeviceInput] = Field(max_length=100)


class RequirementUpdate(RequirementInput):
    expected_revision: int = Field(ge=1)


class CaseUpdate(CaseInput):
    expected_revision: int = Field(ge=1)


class SuiteInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field('', max_length=4000)
    case_ids: list[int] = Field(min_length=1, max_length=200)

    @model_validator(mode='after')
    def unique_cases(self):
        if len(set(self.case_ids)) != len(self.case_ids):
            raise ValueError('Suite cases must be unique')
        return self


class SuiteUpdate(SuiteInput):
    expected_revision: int = Field(ge=1)
    archived: bool = False


class BatchExecution(RunInput):
    @model_validator(mode='after')
    def work_exists(self):
        if self.case_ids:
            raise ValueError('Batch cases come from the selected suite')
        self.device_ids = list(dict.fromkeys(self.device_ids))
        return self


class BatchInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    suite_id: int
    execution: BatchExecution


class RetrySelection(BaseModel):
    run_id: int
    case_keys: list[str] = Field(min_length=1, max_length=201)


class RetryInput(BaseModel):
    name: str = Field('失败项重跑', min_length=1, max_length=160)
    selections: list[RetrySelection] | None = Field(None, min_length=1, max_length=30)

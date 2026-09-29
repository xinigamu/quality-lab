import pytest
from pydantic import ValidationError
from platform_app.schemas import Selector, Step
from platform_app.device import AndroidDevice
from platform_app.demo import DemoDevice, PACKAGE


@pytest.mark.parametrize('value', [-1, 100, 1.5, True, '2'])
def test_instance_is_a_bounded_strict_integer(value):
    with pytest.raises(ValidationError):
        Selector(class_name='android.widget.Button', instance=value)


def test_instance_needs_a_real_selector_and_preserves_zero():
    with pytest.raises(ValidationError):
        Selector(instance=2)
    assert Selector(class_name='android.widget.Button', instance=0).instance == 0
    assert Selector(text='Save').instance is None


def test_android_maps_instance_and_restart_does_not_install_or_clear():
    device = object.__new__(AndroidDevice)
    seen = []
    device.ui = lambda **kw: seen.append(kw)
    device.object({'class_name':'android.widget.Button','instance':0,'text':None})
    assert seen == [{'className':'android.widget.Button','instance':0}]
    device.check_ready = lambda: seen.append('ready')
    device.restart = lambda: seen.append('restart')
    device.perform(Step(action='restart').model_dump())
    assert seen[-2:] == ['ready', 'restart']


def test_demo_instance_counts_matching_nodes():
    device = DemoDevice('fixture', PACKAGE, '2.0-fixed')
    device.page = 'home'
    assert device.exists({'class_name':'android.widget.TextView','instance':2})
    assert not device.exists({'class_name':'android.widget.TextView','instance':3})
    assert device.exists({'text':'My notes','instance':0})
    assert not device.exists({'text':'My notes','instance':1})


def test_demo_ordinal_click_text_and_input_class_are_consistent():
    device = DemoDevice('fixture', PACKAGE, '2.0-fixed')
    device.perform(Step(action='assert_text', selector={'class_name':'android.widget.TextView','instance':1}, value='New note').model_dump())
    device.perform(Step(action='click', selector={'class_name':'android.widget.TextView','instance':1}).model_dump())
    assert device.page == 'edit'
    assert device.exists({'class_name':'android.widget.EditText','instance':0})
    device.crashed = True
    device.perform(Step(action='restart').model_dump())
    assert device.page == 'home' and not device.crashed

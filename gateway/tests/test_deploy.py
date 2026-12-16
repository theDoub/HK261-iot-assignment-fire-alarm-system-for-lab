import json
import os
import shutil
import signal
import stat
import threading
from pathlib import Path

import pytest

import deploy
from setup_boards import Setup


class Prompter:
    def __init__(self, answers=(), secrets=()):
        self.answers = iter(answers)
        self.secrets = iter(secrets)
        self.prompts = []
        self.secret_prompts = []

    def ask(self, prompt):
        self.prompts.append(prompt)
        try:
            return next(self.answers)
        except StopIteration:
            raise AssertionError(f'unexpected prompt: {prompt}')

    def secret(self, prompt):
        self.secret_prompts.append(prompt)
        try:
            return next(self.secrets)
        except StopIteration:
            raise AssertionError(f'unexpected secret prompt: {prompt}')


class Runner:
    def __init__(self, code=0, on_call=None):
        self.code = code
        self.on_call = on_call
        self.calls = []

    def __call__(self, cmd, env=None, cwd=None):
        self.calls.append((list(cmd), env, cwd))
        if self.on_call:
            result = self.on_call(cmd, env, cwd)
            if result is not None:
                return result
        return self.code(cmd) if callable(self.code) else self.code


def write_executable(path, body='#!/bin/sh\nexit 0\n'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def make_repo(tmp_path):
    root = tmp_path / 'repo'
    (root / 'hw' / 'firmware' / 'include').mkdir(parents=True)
    (root / 'hw' / 'firmware' / 'include' / 'config.h').write_text(
        '#pragma once\n#define LOCAL_SMOKE_THRESHOLD_MV 400\n')
    (root / 'hw' / 'firmware' / 'src').mkdir(parents=True)
    (root / 'hw' / 'firmware' / 'src' / 'setup_page.h').write_text('#pragma once\n')
    (root / 'hw' / 'firmware' / 'src' / 'setup_wifi.h').write_text(
        '#pragma once\n#include "../lib/provision/provision.h"\n')
    (root / 'hw' / 'firmware' / 'lib' / 'provision').mkdir(parents=True)
    (root / 'hw' / 'firmware' / 'lib' / 'provision' / 'provision.h').write_text('#pragma once\n')
    tasmota = root / 'hw' / 'tasmota'
    (tasmota / 'patches').mkdir(parents=True)
    (tasmota / 'tests').mkdir(parents=True)
    (tasmota / 'build.sh').write_text('#!/usr/bin/env bash\n')
    (tasmota / 'fire-setup.h').write_text(
        '#pragma once\n#include "../firmware/src/setup_page.h"\n#include "../firmware/src/setup_wifi.h"\n')
    (tasmota / 'fire-pair.h').write_text('#pragma once\n')
    (tasmota / 'patches' / 'node.patch').write_text('patch\n')
    (tasmota / 'patches' / 'notes.txt').write_text('not a patch\n')
    (tasmota / 'user_config_override.h').write_text('#define X 1\n')
    (tasmota / 'platformio_override.ini').write_text('[platformio]\n')
    (tasmota / 'setup-commands.txt').write_text('console commands\n')
    (tasmota / 'tests' / 'test.cpp').write_text('// test\n')
    (tasmota / '.DS_Store').write_bytes(b'finder junk')
    (tasmota / 'dist').mkdir(parents=True)
    (tasmota / 'dist' / 'tasmota32s3.factory.bin').write_bytes(b'image-one')
    frontend = root / 'fe' / 'fire-smoke-figma'
    frontend.mkdir(parents=True)
    lock = frontend / 'pnpm-lock.yaml'
    lock.write_text("lockfileVersion: '9.0'\n")
    modules_root = frontend / 'node_modules'
    (modules_root / '.pnpm').mkdir(parents=True)
    (modules_root / deploy.DASHBOARD_STAMP).write_text(deploy.sha256_file(lock) + '\n')
    (root / 'gateway' / 'tls').mkdir(parents=True)
    return root


@pytest.fixture(autouse=True)
def isolate_mosquitto_paths(monkeypatch):
    monkeypatch.setattr(deploy, 'MOSQUITTO_ROOTS', ())
    monkeypatch.setattr(deploy, 'MOSQUITTO_SYSTEM_DIRS', ())


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path)


@pytest.fixture
def fake_bin(tmp_path):
    bin_dir = tmp_path / 'bin'
    for name in ('git', 'openssl', 'node', 'npm', 'npx', 'pio', 'mosquitto', 'mosquitto_passwd'):
        write_executable(bin_dir / name)
    return bin_dir


def make_app(tmp_path, repo, fake_bin, answers=(), secrets=(), runner=None,
             addresses=None, interactive=True, env=None, platform='darwin'):
    prompter = Prompter(answers, secrets)
    if env is None:
        env = {'PATH': str(fake_bin), 'HOME': str(tmp_path / 'home')}
    app = deploy.Deploy(
        ask=prompter.ask, secret=prompter.secret,
        run=Runner() if runner is None else runner,
        paths=deploy.Paths(root=repo),
        addresses=(lambda: [('en0', '192.168.8.1')]) if addresses is None else addresses,
        env=env, platform=platform,
        isatty=(lambda: True) if interactive else (lambda: False),
    )
    app.prompter = prompter
    return app


def test_parse_selection_orders_and_rejects():
    assert deploy.parse_selection('4,2') == ('build', 'boards')
    assert deploy.parse_selection('2,4,2') == ('build', 'boards')
    assert deploy.parse_selection('4b,4a,node2') == ('node1', 'node2')
    assert deploy.parse_selection('gateway, build') == ('build', 'gateway')
    assert deploy.parse_selection('6,2') == ('build', 'status')
    assert deploy.parse_selection('1') == ('fresh',)
    assert deploy.parse_selection('stop') == ('stop',)
    assert deploy.parse_selection('pair,status') == ('pair', 'status')
    with pytest.raises(ValueError, match='fresh'):
        deploy.parse_selection('1,2')
    with pytest.raises(ValueError):
        deploy.parse_selection('bogus')
    with pytest.raises(ValueError):
        deploy.parse_selection(' , ')


def test_menu_quit_and_selection(tmp_path, repo, fake_bin, capsys):
    app = make_app(tmp_path, repo, fake_bin, answers=['q'])
    assert app.menu() is None
    output = capsys.readouterr().out
    assert ' 1) Fresh all-in-one' in output
    assert 'Steps can be combined: "2,4"' in output

    app = make_app(tmp_path, repo, fake_bin, answers=['bogus', '4,2'])
    assert app.menu() == ('build', 'boards')
    assert 'Unknown choice' in capsys.readouterr().out


def test_non_interactive_allows_only_status_and_stop(tmp_path, repo, fake_bin, capsys):
    runner = Runner()
    app = make_app(tmp_path, repo, fake_bin, runner=runner, interactive=False)
    assert app.run(['build']) == 1
    assert 'interactive terminal' in capsys.readouterr().err
    assert runner.calls == []

    assert deploy.main([], app=app) == 1
    assert 'interactive terminal' in capsys.readouterr().err

    assert app.run(['status']) == 0
    assert 'mosquitto: stopped' in capsys.readouterr().out
    assert app.run(['stop']) == 0


def test_pair_requires_running_python_gateway(tmp_path, repo, fake_bin, capsys):
    app = make_app(tmp_path, repo, fake_bin)
    assert app.run(['pair']) == 1
    assert 'Python gateway running' in capsys.readouterr().err


def test_build_prompts_and_node2_env_default(tmp_path, repo, fake_bin, monkeypatch, capsys):
    runner = Runner()
    app = make_app(tmp_path, repo, fake_bin, answers=['5', '', 'yes'], runner=runner)
    assert app.run(['build']) == 0
    prompts = app.prompter.prompts
    assert any('Smoke sensor ADC GPIO' in prompt for prompt in prompts)
    assert any('Node 2 smoke threshold in mV [400]' in prompt for prompt in prompts)
    assert not any('Hotspot' in prompt or 'token' in prompt or 'Pair the boards' in prompt for prompt in prompts)
    assert not any('Join the hotspot' in prompt for prompt in prompts)
    assert len(runner.calls) == 2
    node1_cmd, node1_env, _ = runner.calls[0]
    assert node1_cmd[0] == 'bash' and node1_cmd[1].endswith('hw/tasmota/build.sh')
    assert node1_env['FIRE_ADC_GPIO'] == '5'
    node2_cmd, node2_env, _ = runner.calls[1]
    assert Path(node2_cmd[0]).name == 'pio'
    assert node2_cmd[1:4] == ['run', '-d', str(repo / 'hw' / 'firmware')]
    assert node2_cmd[4:] == ['-e', 'yolo_uno']
    assert 'PLATFORMIO_BUILD_FLAGS' not in node2_env
    output = capsys.readouterr().out
    assert 'config.h' in output
    assert 'CoreIOT/fire_alarm_detection.json' in output
    state = json.loads((repo / 'gateway' / '.deploy.json').read_text())
    assert state['adc_gpio'] == 5
    assert 'threshold' not in json.dumps(state)
    assert state['node1_build']['adc_gpio'] == 5
    assert 'inputs_sha256' in state['node1_build'] and 'image_sha256' in state['node1_build']


def test_saved_adc_default_and_threshold_override(tmp_path, repo, fake_bin, capsys):
    deploy.save_state({'adc_gpio': 7}, repo / 'gateway' / '.deploy.json')
    runner = Runner()
    app = make_app(tmp_path, repo, fake_bin, answers=['', '650', 'yes'], runner=runner)
    assert app.run(['build']) == 0
    assert any('[7]' in prompt for prompt in app.prompter.prompts)
    node2_cmd, node2_env, _ = runner.calls[1]
    assert node2_env['PLATFORMIO_BUILD_FLAGS'] == '-DLOCAL_SMOKE_THRESHOLD_MV=650'
    output = capsys.readouterr().out
    assert '650' in output and 'config.h' in output


def test_threshold_default_and_node2_env(repo):
    assert deploy.smoke_threshold_default(repo) == 400
    config = repo / 'hw' / 'firmware' / 'include' / 'config.h'
    config.write_text('#define LOCAL_SMOKE_THRESHOLD_MV 550\n')
    assert deploy.smoke_threshold_default(repo) == 550
    env = deploy.node2_env(550, 550, base={'PATH': 'x', 'PLATFORMIO_BUILD_FLAGS': 'stale'})
    assert 'PLATFORMIO_BUILD_FLAGS' not in env
    assert env['PATH'] == 'x'
    env = deploy.node2_env(600, 550, base={'PATH': 'x'})
    assert env['PLATFORMIO_BUILD_FLAGS'] == '-DLOCAL_SMOKE_THRESHOLD_MV=600'
    config.write_text('#pragma once\n')
    with pytest.raises(deploy.DeployError):
        deploy.smoke_threshold_default(repo)


def test_gpio_rules(tmp_path, repo, fake_bin, capsys):
    app = make_app(tmp_path, repo, fake_bin,
                   answers=['3', '11', 'abc', '0', '6', '6', '11', '11', '12'])
    assert app._ask_gpio('ADC', 1, 1, 10) == 6
    # ADC pin 3 is reserved; 11 is outside ADC range; text and 0 are rejected.
    assert app._ask_gpio('SDA', 1, 1, 48, {6}) == 11
    assert app._ask_gpio('SCL', 1, 1, 48, {6, 11}) == 12
    output = capsys.readouterr().out
    assert 'reserved' in output and 'already used' in output
    reserved_app = make_app(tmp_path, repo, fake_bin,
                            answers=[str(pin) for pin in (0, 3, 19, 20, 22, 23, 24, 25, 26, 32, 45, 46)] + ['5'])
    assert reserved_app._ask_gpio('pin', 1, 1, 48) == 5
    assert set(range(22, 26)) <= deploy.RESERVED_GPIOS


def test_collect_rejects_reserved_and_duplicate_gpios(tmp_path, repo, fake_bin, capsys):
    answers = ['3', '2', '', 'lab', '2', '11', '11', '12', 'no', 'no']
    secrets = ['wifi-secret-1', 'wifi-secret-1', 'node1-secret', 'node1-secret',
               'node2-secret', 'node2-secret']
    app = make_app(tmp_path, repo, fake_bin, answers=answers, secrets=secrets)
    collected = app.collect_answers(build=True, gateway_step=False, roles=('node1', 'node2'), ask_pair=True)
    assert collected.adc_gpio == 2
    assert collected.sda_gpio == 11
    assert collected.scl_gpio == 12
    output = capsys.readouterr().out
    assert 'reserved' in output
    assert 'already used' in output


def test_gateway_prompts_tokens_and_generate_password(tmp_path, repo, fake_bin, monkeypatch, capsys):
    states = []
    def fake_gateway(app):
        states.append((app.answers.coreiot_token, app.answers.dashboard_token,
                       app.answers.passwords.copy(), app.answers.address))
    monkeypatch.setattr(deploy, 'gateway', fake_gateway)
    runner = Runner()
    app = make_app(tmp_path, repo, fake_bin, runner=runner,
                   answers=['no', 'yes', '', '192.168.8.1'],
                   secrets=['new-core-token', 'new-dash-token',
                            'gateway-secret-1', 'gateway-secret-1'])
    assert app.run(['gateway']) == 0
    assert states == [('new-core-token', 'new-dash-token', {'gateway': 'gateway-secret-1'}, '192.168.8.1')]
    prompts = app.prompter.prompts
    assert all('Hotspot SSID' not in prompt and 'I2C' not in prompt and 'ADC' not in prompt for prompt in prompts)
    assert all('Pair the boards' not in prompt for prompt in prompts)
    assert not runner.calls  # dashboard packages already up to date
    output = capsys.readouterr().out
    assert 'new-core-token' not in output and 'new-dash-token' not in output and 'gateway-secret-1' not in output



def test_token_enter_keeps_current(tmp_path, repo, fake_bin, monkeypatch, capsys):
    (repo / 'gateway' / '.env').write_text('COREIOT_GATEWAY_TOKEN=old-token\nGATEWAY_API_TOKEN=\n')
    recorded = {}
    monkeypatch.setattr(deploy, 'gateway', lambda app: recorded.update(
        coreiot=app.answers.coreiot_token, coreiot_status=app.answers.coreiot_status,
        dashboard=app.answers.dashboard_token, dashboard_status=app.answers.dashboard_status))
    app = make_app(tmp_path, repo, fake_bin, answers=['yes', 'yes', '', '192.168.8.1'],
                   secrets=['', ''])
    assert app.run(['gateway']) == 0
    assert recorded == {'coreiot': 'old-token', 'coreiot_status': 'kept',
                        'dashboard': '', 'dashboard_status': 'empty'}
    output = capsys.readouterr().out
    assert 'CoreIOT gateway token: kept' in output
    assert 'Dashboard access token: empty' in output
    assert 'old-token' not in output


def test_masked_summary_state_and_secrets(tmp_path, repo, fake_bin, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(deploy, 'gateway', lambda app: called.append('gateway'))
    monkeypatch.setattr(deploy, 'boards', lambda app, roles: called.append(roles))
    monkeypatch.setattr(deploy, 'pair', lambda app: called.append('pair'))
    runner = Runner()
    app = make_app(tmp_path, repo, fake_bin, runner=runner,
                   answers=['1', '', 'lab-hotspot', '11', '12', 'yes', 'yes', 'yes', '', '192.168.8.1'],
                   secrets=['coreiot-secret-value', 'dash-secret-value',
                            'wifi-secret-123', 'wifi-secret-123'])
    assert app.run('2,3,4') == 0
    assert called == ['gateway', ('node1', 'node2'), 'pair']
    answers = app.answers
    assert len(answers.passwords) == 3
    secret_values = [answers.coreiot_token, answers.dashboard_token, answers.wpass,
                     *answers.passwords.values()]
    captured = capsys.readouterr()
    for secret in secret_values:
        assert secret and secret not in captured.out + captured.err
        assert secret not in repr(answers) and secret not in str(answers)
    assert 'CoreIOT gateway token: set' in captured.out
    assert 'Dashboard access token: set' in captured.out
    assert 'Hotspot password: set' in captured.out
    assert 'gateway broker password: generated' in captured.out
    assert 'node1 broker password: generated' in captured.out
    assert answers.coreiot_status == 'set'
    state_text = (repo / 'gateway' / '.deploy.json').read_text()
    state = json.loads(state_text)
    assert state['adc_gpio'] == 1 and state['ssid'] == 'lab-hotspot'
    assert state['sda_gpio'] == 11 and state['scl_gpio'] == 12
    assert state['address'] == '192.168.8.1'
    assert 'threshold' not in state
    assert 'password' not in state_text.lower() and 'token' not in state_text.lower()
    for secret in secret_values:
        assert secret not in state_text
    # Stage C address question comes after the summary confirmation and stage B.
    prompts = app.prompter.prompts
    confirm_index = next(i for i, prompt in enumerate(prompts) if 'Continue?' in prompt)
    pause_index = next(i for i, prompt in enumerate(prompts) if 'Join the hotspot' in prompt)
    address_index = next(i for i, prompt in enumerate(prompts) if 'Laptop IPv4' in prompt)
    assert confirm_index < pause_index < address_index
    assert len(runner.calls) == 2


def test_fresh_summary_and_flow(tmp_path, repo, fake_bin, monkeypatch, capsys):
    app = make_app(tmp_path, repo, fake_bin)
    app.fresh = True
    app.answers.threshold_mv = 400
    app.answers.coreiot_status = 'empty'
    app.answers.dashboard_status = 'empty'
    app.answers.wpass_status = 'set'
    app.answers.password_status = {'gateway': 'generated', 'node1': 'generated', 'node2': 'generated'}
    app.answers.pair = False
    app.print_summary(True, True, ('node1', 'node2'), True)
    output = capsys.readouterr().out
    assert 'Erased:' in output and 'Replaced:' in output and 'Kept:' in output
    assert 'pairing journal' in output and 'CoreIOT token' in output

    called = []
    monkeypatch.setattr(deploy.Deploy, 'install_dashboard_packages', lambda self: called.append('dashboard'))
    monkeypatch.setattr(deploy.Deploy, 'build_firmware', lambda self: called.append('build'))
    monkeypatch.setattr(deploy, 'gateway', lambda app: called.append('gateway'))
    monkeypatch.setattr(deploy, 'boards', lambda app, roles: called.append(roles))
    monkeypatch.setattr(deploy, 'pair', lambda app: called.append('pair'))
    app = make_app(tmp_path, repo, fake_bin,
                   answers=['1', '', 'lab-hotspot', '11', '12', 'yes', 'yes', 'yes', '', '192.168.8.1'],
                   secrets=['token-core', 'token-dash', 'wifi-secret-123', 'wifi-secret-123'])
    assert app.run(['fresh']) == 0
    assert called == ['dashboard', 'build', 'gateway', ('node1', 'node2'), 'pair']
    assert any('Pair the boards at the end? [yes/no]:' in prompt for prompt in app.prompter.prompts)


def test_fresh_skips_pair_when_declined(tmp_path, repo, fake_bin, monkeypatch):
    called = []
    monkeypatch.setattr(deploy.Deploy, 'install_dashboard_packages', lambda self: called.append('dashboard'))
    monkeypatch.setattr(deploy.Deploy, 'build_firmware', lambda self: called.append('build'))
    monkeypatch.setattr(deploy, 'gateway', lambda app: called.append('gateway'))
    monkeypatch.setattr(deploy, 'boards', lambda app, roles: called.append(roles))
    monkeypatch.setattr(deploy, 'pair', lambda app: called.append('pair'))
    app = make_app(tmp_path, repo, fake_bin,
                   answers=['1', '', 'lab-hotspot', '11', '12', 'yes', 'no', 'yes', '', '192.168.8.1'],
                   secrets=['token-core', 'token-dash', 'wifi-secret-123', 'wifi-secret-123'])
    assert app.run(['fresh']) == 0
    assert called == ['dashboard', 'build', 'gateway', ('node1', 'node2')]


def test_board_prompt_pair_default_has_no_preselected_answer(tmp_path, repo, fake_bin, capsys):
    setup = Setup(ask=Prompter(['', 'yes']).ask, secret=lambda prompt: '')
    # An empty answer is rejected because no default is preselected.
    assert setup.choice('Pair the boards at the end? [yes/no]: ', ('yes', 'no')) == 'yes'
    assert 'Choose yes, no.' in capsys.readouterr().out


def test_cancel_before_changes(tmp_path, repo, fake_bin, monkeypatch, capsys):
    runner = Runner()
    def forbidden(*args):
        raise AssertionError('should not run')
    monkeypatch.setattr(deploy, 'gateway', forbidden)
    app = make_app(tmp_path, repo, fake_bin, runner=runner, answers=['1', '', 'no'])
    assert app.run(['build']) == 0
    assert 'Cancelled.' in capsys.readouterr().out
    assert runner.calls == []
    assert not (repo / 'gateway' / '.deploy.json').exists()


def test_state_corrupt_reported_and_ignored(tmp_path, capsys):
    path = tmp_path / 'gateway' / '.deploy.json'
    path.parent.mkdir(parents=True)
    path.write_text('{broken')
    assert deploy.load_state(path) == {}
    assert 'unreadable' in capsys.readouterr().out
    path.write_text('[1, 2]')
    assert deploy.load_state(path) == {}
    assert 'unreadable' in capsys.readouterr().out
    deploy.save_state({'adc_gpio': 4}, path)
    assert deploy.load_state(path) == {'adc_gpio': 4}
    assert [item.name for item in path.parent.iterdir()] == ['.deploy.json']


def test_save_state_atomic_cleans_temp_on_failure(tmp_path, monkeypatch):
    path = tmp_path / 'gateway' / '.deploy.json'
    def fail(src, dst):
        raise OSError('replace failed')
    monkeypatch.setattr(os, 'replace', fail)
    with pytest.raises(OSError):
        deploy.save_state({'adc_gpio': 4}, path)
    assert not path.exists()
    assert list(path.parent.iterdir()) == []


def test_missing_tool_paths(tmp_path, repo, fake_bin, capsys):
    empty = tmp_path / 'emptybin'
    empty.mkdir()
    env = {'PATH': str(empty), 'HOME': str(tmp_path / 'home')}
    app = make_app(tmp_path, repo, fake_bin, env=env)
    assert app.check_tools(('gateway',)) is False
    output = capsys.readouterr().out
    for tool in ('openssl', 'node', 'npm'):
        assert f'Missing required tool: {tool}' in output
    assert 'brew install node' in output and 'brew install openssl' in output

    app = make_app(tmp_path, repo, fake_bin, env=env, answers=['no'])
    assert app.check_tools(('build',)) is False
    output = capsys.readouterr().out
    assert 'Missing required tool: git' in output

    # git present, pio missing: offer declined.
    only_git = tmp_path / 'onlygit'
    write_executable(only_git / 'git')
    app = make_app(tmp_path, repo, fake_bin, env={'PATH': str(only_git), 'HOME': str(tmp_path / 'home')},
                   answers=['no'])
    assert app.check_tools(('build',)) is False
    assert any('PlatformIO was not found' in prompt for prompt in app.prompter.prompts)
    assert 'PlatformIO is required' in capsys.readouterr().out


def test_missing_mosquitto_macos_and_linux(tmp_path, repo, fake_bin, capsys):
    bin_dir = tmp_path / 'no-mosq-bin'
    for name in ('git', 'openssl', 'node', 'npm'):
        write_executable(bin_dir / name)
    env = {'PATH': str(bin_dir), 'HOME': str(tmp_path / 'home')}
    app = make_app(tmp_path, repo, fake_bin, env=env, platform='darwin', answers=['no'])
    assert app.check_tools(('gateway',)) is False
    assert 'brew install mosquitto' in capsys.readouterr().out

    app = make_app(tmp_path, repo, fake_bin, env=env, platform='linux')
    assert app.check_tools(('gateway',)) is False
    assert 'sudo apt install mosquitto mosquitto-clients' in capsys.readouterr().out


def test_offer_platformio_install(tmp_path, repo, fake_bin, capsys):
    only_git = tmp_path / 'onlygit'
    write_executable(only_git / 'git')
    home = tmp_path / 'home'
    penv_pio = home / '.platformio' / 'penv' / 'bin' / 'pio'

    def on_call(cmd, env, cwd):
        if 'install' in cmd and 'platformio' in cmd:
            write_executable(penv_pio)
        return 0

    runner = Runner(on_call=on_call)
    app = make_app(tmp_path, repo, fake_bin, runner=runner,
                   env={'PATH': str(only_git), 'HOME': str(home)}, answers=['yes'])
    assert app.check_tools(('build',)) is True
    assert len(runner.calls) == 2
    assert runner.calls[0][0][1:] == ['-m', 'venv', str(home / '.platformio' / 'penv')]
    assert runner.calls[1][0] == [str(home / '.platformio' / 'penv' / 'bin' / 'python'),
                                  '-m', 'pip', 'install', 'platformio']
    assert 'Installing PlatformIO' in capsys.readouterr().out


def test_offer_mosquitto_brew_install(tmp_path, repo, fake_bin, monkeypatch, capsys):
    bin_dir = tmp_path / 'no-mosq-bin'
    for name in ('git', 'openssl', 'node', 'npm'):
        write_executable(bin_dir / name)
    mosq_root = tmp_path / 'mosquitto'
    monkeypatch.setattr(deploy, 'MOSQUITTO_ROOTS', (str(mosq_root),))

    def on_call(cmd, env, cwd):
        if cmd[:3] == ['brew', 'install', 'mosquitto']:
            write_executable(mosq_root / 'sbin' / 'mosquitto')
            write_executable(mosq_root / 'sbin' / 'mosquitto_passwd')
        return 0

    runner = Runner(on_call=on_call)
    app = make_app(tmp_path, repo, fake_bin, runner=runner,
                   env={'PATH': str(bin_dir), 'HOME': str(tmp_path / 'home')}, answers=['yes'])
    assert app.check_tools(('gateway',)) is True
    assert runner.calls[0][0] == ['brew', 'install', 'mosquitto']


def test_find_pio_and_mosquitto_lookups(tmp_path):
    home = tmp_path / 'home'
    env = {'PATH': '', 'HOME': str(home)}
    assert deploy.find_pio(env) is None
    penv_pio = write_executable(home / '.platformio' / 'penv' / 'bin' / 'pio')
    assert deploy.find_pio(env) == str(penv_pio)
    bin_dir = tmp_path / 'bin'
    write_executable(bin_dir / 'pio')
    assert deploy.find_pio({'PATH': str(bin_dir)}) == str(bin_dir / 'pio')

    roots = tmp_path / 'opt'
    assert deploy.find_mosquitto('mosquitto', env={'PATH': ''}, roots=(str(roots),), system_dirs=()) is None
    mosq = write_executable(roots / 'bin' / 'mosquitto')
    assert deploy.find_mosquitto('mosquitto', env={'PATH': ''}, roots=(str(roots),), system_dirs=()) == str(mosq)
    sys_dir = tmp_path / 'sbin'
    sys_mosq = write_executable(sys_dir / 'mosquitto')
    assert deploy.find_mosquitto('mosquitto', env={'PATH': ''}, roots=(), system_dirs=(str(sys_dir),)) == str(sys_mosq)
    path_mosq = write_executable(bin_dir / 'mosquitto')
    assert deploy.find_mosquitto('mosquitto', env={'PATH': str(bin_dir)}, roots=(), system_dirs=()) == str(path_mosq)


def test_node1_record_and_staleness(tmp_path, repo, fake_bin, capsys):
    runner = Runner()
    app = make_app(tmp_path, repo, fake_bin, answers=['4', '', 'yes'], runner=runner)
    assert app.run(['build']) == 0
    state = json.loads((repo / 'gateway' / '.deploy.json').read_text())
    record = state['node1_build']
    assert record['adc_gpio'] == 4
    assert deploy.node1_build_matches(state, repo) is True
    files = [str(p) for p in deploy.node1_input_files(repo)]
    for rel in ('hw/tasmota/build.sh', 'hw/tasmota/fire-setup.h', 'hw/tasmota/fire-pair.h',
                'hw/tasmota/user_config_override.h', 'hw/tasmota/platformio_override.ini',
                'hw/tasmota/patches/node.patch', 'hw/firmware/src/setup_page.h',
                'hw/firmware/src/setup_wifi.h', 'hw/firmware/lib/provision/provision.h'):
        assert rel in files
    for rel in ('hw/tasmota/setup-commands.txt', 'hw/tasmota/tests/test.cpp',
                'hw/tasmota/.DS_Store', 'hw/tasmota/patches/notes.txt',
                'hw/tasmota/dist/tasmota32s3.factory.bin'):
        assert rel not in files
    for rel in ('hw/tasmota/setup-commands.txt', 'hw/tasmota/tests/test.cpp',
                'hw/tasmota/.DS_Store', 'hw/tasmota/patches/notes.txt'):
        extra = repo / rel
        original = extra.read_bytes()
        extra.write_bytes(original + b'changed')
        assert deploy.node1_build_matches(state, repo) is True
        extra.write_bytes(original)
    override = repo / 'hw' / 'tasmota' / 'platformio_override.ini'
    override_original = override.read_text()
    override.write_text(override_original + '# changed\n')
    assert deploy.node1_build_matches(state, repo) is False
    override.write_text(override_original)
    assert deploy.node1_build_matches(state, repo) is True

    patch = repo / 'hw' / 'tasmota' / 'patches' / 'node.patch'
    original = patch.read_text()
    patch.write_text('changed\n')
    assert deploy.node1_build_matches(state, repo) is False
    patch.write_text(original)
    assert deploy.node1_build_matches(state, repo) is True

    shared = repo / 'hw' / 'firmware' / 'lib' / 'provision' / 'provision.h'
    shared_original = shared.read_text()
    shared.write_text('#pragma once\n// changed shared header\n')
    assert deploy.node1_build_matches(state, repo) is False
    shared.write_text(shared_original)
    assert deploy.node1_build_matches(state, repo) is True

    # Changing the dist file does not alter the input hash, but the image no longer matches its record.
    inputs_before = deploy.node1_inputs_hash(repo)
    (repo / 'hw' / 'tasmota' / 'dist' / 'tasmota32s3.factory.bin').write_bytes(b'other')
    assert deploy.node1_inputs_hash(repo) == inputs_before
    assert deploy.node1_build_matches(state, repo) is False

    assert deploy.node1_build_matches({}, repo) is False
    assert deploy.node1_build_matches({'node1_build': record}, tmp_path / 'missing') is False


def test_build_failure_stops_run(tmp_path, repo, fake_bin, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(deploy, 'gateway', lambda app: called.append('gateway'))
    runner = Runner(code=lambda cmd: 1 if cmd[0] == 'bash' else 0)
    app = make_app(tmp_path, repo, fake_bin, answers=['1', '', 'yes'], runner=runner)
    assert app.run(['build']) == 1
    error = capsys.readouterr().err
    assert 'Node 1 build failed' in error
    assert len(runner.calls) == 1
    assert called == []

    runner = Runner(code=lambda cmd: 1 if Path(cmd[0]).name == 'pio' else 0)
    app = make_app(tmp_path, repo, fake_bin, answers=['1', '', 'yes'], runner=runner)
    assert app.run(['build']) == 1
    error = capsys.readouterr().err
    assert 'Node 2 build failed' in error
    assert 'Node 2 build failed' in error and len(runner.calls) == 2
    state = json.loads((repo / 'gateway' / '.deploy.json').read_text())
    assert deploy.node1_build_matches(state, repo) is True


def test_build_node1_records_input_hash_computed_before_build(
        tmp_path, repo, fake_bin, capsys):
    expected_inputs = deploy.node1_inputs_hash(repo)
    patch = repo / 'hw' / 'tasmota' / 'patches' / 'node.patch'

    def on_call(cmd, env, cwd):
        if cmd and cmd[0] == 'bash':
            patch.write_text('edited during build\n')
        return 0

    app = make_app(tmp_path, repo, fake_bin, answers=['1', '', 'yes'], runner=Runner(on_call=on_call))
    assert app.run(['build']) == 0
    state = json.loads((repo / 'gateway' / '.deploy.json').read_text())
    assert state['node1_build']['inputs_sha256'] == expected_inputs
    assert deploy.node1_inputs_hash(repo) != expected_inputs
    assert deploy.node1_build_matches(state, repo) is False


def test_boards_with_explicit_pair_does_not_ask_and_pairs_once(
        tmp_path, repo, fake_bin, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(deploy, 'boards', lambda app, roles: called.append(roles))
    monkeypatch.setattr(deploy, 'pair', lambda app: called.append('pair'))
    app = make_app(
        tmp_path, repo, fake_bin, runner=Runner(),
        answers=['', 'lab', '11', '12', 'yes', 'yes', '', '192.168.8.1'],
        secrets=['wifi-secret-1', 'wifi-secret-1'])
    assert app.run('4,5') == 0
    assert called == [('node1', 'node2'), 'pair']
    prompts = app.prompter.prompts
    assert not any('Pair the boards at the end' in prompt for prompt in prompts)
    assert 'Pair the boards at the end' not in capsys.readouterr().out


def test_boards_only_avoids_adc_from_valid_build_record(tmp_path, repo, fake_bin, capsys):
    app = make_app(tmp_path, repo, fake_bin, answers=['4', '', 'yes'], runner=Runner())
    assert app.run(['build']) == 0
    state_path = repo / 'gateway' / '.deploy.json'
    state = deploy.load_state(state_path)
    state['adc_gpio'] = 7
    deploy.save_state(state, state_path)
    app = make_app(tmp_path, repo, fake_bin,
                   answers=['', 'lab', '4', '11', '11', '12', 'yes'],
                   secrets=['wifi-secret-1', 'wifi-secret-1'])
    collected = app.collect_answers(build=False, gateway_step=False, roles=('node1', 'node2'), ask_pair=False)
    assert collected.sda_gpio == 11
    assert collected.scl_gpio == 12
    output = capsys.readouterr().out
    assert 'already used' in output


def test_boards_only_falls_back_to_saved_adc_when_record_invalid(tmp_path, repo, fake_bin, capsys):
    deploy.save_state(
        {'adc_gpio': 7, 'node1_build': {'adc_gpio': 4, 'image_sha256': 'bogus',
                                        'inputs_sha256': 'bogus'}},
        repo / 'gateway' / '.deploy.json')
    app = make_app(tmp_path, repo, fake_bin,
                   answers=['', 'lab', '7', '11', '11', '12', 'yes'],
                   secrets=['wifi-secret-1', 'wifi-secret-1'])
    collected = app.collect_answers(build=False, gateway_step=False, roles=('node1', 'node2'), ask_pair=False)
    assert collected.sda_gpio == 11
    assert collected.scl_gpio == 12
    assert 'already used' in capsys.readouterr().out


def test_boards_also_checks_mosquitto(tmp_path, repo, fake_bin, capsys):
    only_pio = tmp_path / 'onlypio'
    write_executable(only_pio / 'pio')
    env = {'PATH': str(only_pio), 'HOME': str(tmp_path / 'home')}
    app = make_app(tmp_path, repo, fake_bin, env=env, platform='darwin', answers=['no'])
    assert app.check_tools(('boards',)) is False
    assert any('brew install mosquitto' in prompt for prompt in app.prompter.prompts)
    assert 'brew install mosquitto' in capsys.readouterr().out
    app = make_app(tmp_path, repo, fake_bin, env=env, platform='linux')
    assert app.check_tools(('boards',)) is False
    assert 'sudo apt install mosquitto mosquitto-clients' in capsys.readouterr().out


def test_dashboard_needs_install(tmp_path):
    frontend = tmp_path / 'fe'
    node_modules = frontend / 'node_modules'
    lock = frontend / 'pnpm-lock.yaml'
    frontend.mkdir()
    with pytest.raises(deploy.DeployError):
        deploy.dashboard_needs_install(frontend)
    lock.write_text('lock')
    digest = deploy.sha256_file(lock)
    assert deploy.dashboard_needs_install(frontend) is True

    (node_modules / '.pnpm').mkdir(parents=True)
    assert deploy.dashboard_needs_install(frontend) is True
    stamp = node_modules / deploy.DASHBOARD_STAMP
    stamp.write_text(digest + '\n')
    assert deploy.dashboard_needs_install(frontend) is False

    stamp.write_text('0' * 64 + '\n')
    assert deploy.dashboard_needs_install(frontend) is True
    stamp.write_text(digest + '\n')
    lock.write_text('lock-changed')
    assert deploy.dashboard_needs_install(frontend) is True
    lock.write_text('lock')
    assert deploy.dashboard_needs_install(frontend) is False

    (node_modules / '.package-lock.json').write_text('{}')
    assert deploy.dashboard_needs_install(frontend) is True


def test_unchanged_lockfile_with_newer_mtime_does_not_reinstall(tmp_path, repo, fake_bin, capsys):
    frontend = repo / 'fe' / 'fire-smoke-figma'
    node_modules = frontend / 'node_modules'
    lock = frontend / 'pnpm-lock.yaml'
    assert deploy.dashboard_needs_install(frontend) is False
    newer = lock.stat().st_mtime + 10000
    os.utime(lock, (newer, newer))
    os.utime(node_modules, (newer - 20000, newer - 20000))
    assert deploy.dashboard_needs_install(frontend) is False

    runner = Runner()
    app = make_app(tmp_path, repo, fake_bin, runner=runner)
    app.install_dashboard_packages()
    assert runner.calls == []


def make_pnpm_tree(node_modules, marker_name, marker_content):
    node_modules.mkdir(parents=True)
    (node_modules / '.pnpm').mkdir()
    (node_modules / marker_name).write_text(marker_content)


def make_complete_modules(node_modules, marker_name, marker_content, digest):
    make_pnpm_tree(node_modules, marker_name, marker_content)
    (node_modules / deploy.DASHBOARD_STAMP).write_text(digest + '\n')


def make_npm_modules(node_modules):
    if node_modules.exists():
        shutil.rmtree(node_modules)
    node_modules.mkdir()
    (node_modules / '.package-lock.json').write_text('{}')
    (node_modules / 'junk.js').write_text('old')


def test_dashboard_pnpm_modules_without_stamp_installs_in_place(tmp_path, repo, fake_bin, capsys):
    frontend = repo / 'fe' / 'fire-smoke-figma'
    node_modules = frontend / 'node_modules'
    lock = frontend / 'pnpm-lock.yaml'
    digest = deploy.sha256_file(lock)
    marker = node_modules / 'old-pnpm-marker.js'
    marker.write_text('keep')
    stamp = node_modules / deploy.DASHBOARD_STAMP
    stamp.unlink()
    os.utime(node_modules, None)
    assert deploy.dashboard_needs_install(frontend) is True
    backup = repo / 'gateway' / deploy.DASHBOARD_BACKUP
    seen = {}

    def on_call(cmd, env, cwd):
        seen['marker'] = marker.exists()
        seen['backup'] = backup.exists()
        seen['stamp_during'] = stamp.exists()
        seen['env'] = env
        return 0

    runner = Runner(on_call=on_call)
    app = make_app(tmp_path, repo, fake_bin, runner=runner)
    app.install_dashboard_packages()
    assert seen['marker'] is True
    assert seen['backup'] is False
    assert seen['stamp_during'] is False
    assert seen['env']['CI'] == 'true'
    cmd, env, cwd = runner.calls[0]
    assert cmd == ['npx', '--yes', 'pnpm@10.25.0', 'install', '--frozen-lockfile']
    assert cwd == frontend
    assert stamp.read_text().strip() == digest
    assert deploy.dashboard_needs_install(frontend) is False


def test_interrupted_install_over_pnpm_folder_installs_again_on_next_run(
        tmp_path, repo, fake_bin, capsys):
    frontend = repo / 'fe' / 'fire-smoke-figma'
    node_modules = frontend / 'node_modules'
    lock = frontend / 'pnpm-lock.yaml'
    lock.write_text("lockfileVersion: '9.0'\n# changed\n")
    digest = deploy.sha256_file(lock)
    stamp = node_modules / deploy.DASHBOARD_STAMP
    assert stamp.read_text().strip() != digest
    assert deploy.dashboard_needs_install(frontend) is True

    def interrupt(cmd, env, cwd):
        (node_modules / 'partial.js').write_text('partial')
        raise KeyboardInterrupt

    app = make_app(tmp_path, repo, fake_bin, runner=Runner(on_call=interrupt))
    with pytest.raises(KeyboardInterrupt):
        app.install_dashboard_packages()
    assert not stamp.exists()
    os.utime(node_modules, None)
    assert deploy.dashboard_needs_install(frontend) is True

    runner = Runner()
    app = make_app(tmp_path, repo, fake_bin, runner=runner)
    app.install_dashboard_packages()
    assert len(runner.calls) == 1
    assert runner.calls[0][0] == ['npx', '--yes', 'pnpm@10.25.0', 'install', '--frozen-lockfile']
    assert stamp.read_text().strip() == digest
    assert deploy.dashboard_needs_install(frontend) is False


def test_dashboard_install_moves_foreign_modules_aside_and_replaces(tmp_path, repo, fake_bin, capsys):
    frontend = repo / 'fe' / 'fire-smoke-figma'
    node_modules = frontend / 'node_modules'
    digest = deploy.sha256_file(frontend / 'pnpm-lock.yaml')
    make_npm_modules(node_modules)
    backup = repo / 'gateway' / deploy.DASHBOARD_BACKUP
    seen = {}

    def on_call(cmd, env, cwd):
        seen['node_modules_during'] = node_modules.exists()
        seen['backup_content'] = (backup / 'junk.js').read_text()
        seen['run_mode'] = stat.S_IMODE((repo / 'gateway' / '.run').stat().st_mode)
        make_pnpm_tree(node_modules, 'new.js', 'new')
        return 0

    runner = Runner(on_call=on_call)
    app = make_app(tmp_path, repo, fake_bin, runner=runner)
    app.install_dashboard_packages()
    assert seen['node_modules_during'] is False
    assert seen['backup_content'] == 'old'
    assert seen['run_mode'] == 0o700
    assert not backup.exists()
    assert (node_modules / 'new.js').read_text() == 'new'
    assert not (node_modules / 'junk.js').exists()
    assert (node_modules / deploy.DASHBOARD_STAMP).read_text().strip() == digest
    assert deploy.dashboard_needs_install(frontend) is False
    assert 'not installed by pnpm' in capsys.readouterr().out


def test_dashboard_install_failure_restores_foreign_modules(tmp_path, repo, fake_bin, capsys):
    frontend = repo / 'fe' / 'fire-smoke-figma'
    node_modules = frontend / 'node_modules'
    make_npm_modules(node_modules)
    backup = repo / 'gateway' / deploy.DASHBOARD_BACKUP

    def on_call(cmd, env, cwd):
        node_modules.mkdir()
        (node_modules / 'partial.js').write_text('partial')
        return 1

    app = make_app(tmp_path, repo, fake_bin, runner=Runner(on_call=on_call))
    with pytest.raises(deploy.DeployError, match='internet connection'):
        app.install_dashboard_packages()
    assert (node_modules / 'junk.js').read_text() == 'old'
    assert not (node_modules / 'partial.js').exists()
    assert not backup.exists()
    assert stat.S_IMODE((repo / 'gateway' / '.run').stat().st_mode) == 0o700
    assert app._undo == []


def test_dashboard_install_ctrl_c_restores_foreign_modules_via_undo_hook(
        tmp_path, repo, fake_bin, capsys):
    frontend = repo / 'fe' / 'fire-smoke-figma'
    node_modules = frontend / 'node_modules'
    make_npm_modules(node_modules)
    backup = repo / 'gateway' / deploy.DASHBOARD_BACKUP

    def on_call(cmd, env, cwd):
        if cmd[0] == 'npx':
            node_modules.mkdir()
            (node_modules / 'partial.js').write_text('partial')
            raise KeyboardInterrupt
        return 0

    app = make_app(tmp_path, repo, fake_bin, runner=Runner(on_call=on_call),
                   answers=['yes', 'yes'], secrets=['', ''])
    assert app.run(['gateway']) == 130
    assert (node_modules / 'junk.js').read_text() == 'old'
    assert not (node_modules / 'partial.js').exists()
    assert not backup.exists()
    assert app._undo == []
    output = capsys.readouterr()
    assert 'Stopped during Dashboard packages.' in output.out
    assert 'Traceback' not in output.out + output.err


def test_dashboard_install_success_undo_is_not_run_on_later_failure(
        tmp_path, repo, fake_bin, monkeypatch, capsys):
    frontend = repo / 'fe' / 'fire-smoke-figma'
    node_modules = frontend / 'node_modules'
    digest = deploy.sha256_file(frontend / 'pnpm-lock.yaml')
    make_npm_modules(node_modules)
    backup = repo / 'gateway' / deploy.DASHBOARD_BACKUP

    def on_call(cmd, env, cwd):
        if cmd[0] == 'npx':
            make_pnpm_tree(node_modules, 'new.js', 'new')
        return 0

    def failing_gateway(app):
        assert not backup.exists()
        raise RuntimeError('later step failed')

    monkeypatch.setattr(deploy, 'gateway', failing_gateway)
    app = make_app(tmp_path, repo, fake_bin, runner=Runner(on_call=on_call),
                   answers=['yes', 'yes', '', '192.168.8.1'], secrets=['', ''])
    assert app.run(['gateway']) == 1
    assert (node_modules / 'new.js').read_text() == 'new'
    assert not (node_modules / 'junk.js').exists()
    assert not backup.exists()
    assert (node_modules / deploy.DASHBOARD_STAMP).read_text().strip() == digest
    assert app._undo == []
    captured = capsys.readouterr()
    assert 'RuntimeError' in captured.err


def test_dashboard_recovers_backup_from_interrupted_run(tmp_path, repo, fake_bin, capsys):
    frontend = repo / 'fe' / 'fire-smoke-figma'
    node_modules = frontend / 'node_modules'
    digest = deploy.sha256_file(frontend / 'pnpm-lock.yaml')
    backup = repo / 'gateway' / deploy.DASHBOARD_BACKUP
    backup.parent.mkdir(parents=True)

    # Missing node_modules: restore the moved copy.
    shutil.rmtree(node_modules)
    make_complete_modules(backup, 'old.js', 'old', digest)
    runner = Runner()
    app = make_app(tmp_path, repo, fake_bin, runner=runner)
    app.install_dashboard_packages()
    assert (node_modules / 'old.js').read_text() == 'old'
    assert not backup.exists()
    assert runner.calls == []
    assert 'Restored' in capsys.readouterr().out

    # Incomplete node_modules (a partial pnpm tree without the success stamp): restore the moved copy.
    shutil.rmtree(node_modules)
    make_pnpm_tree(node_modules, 'partial.js', 'partial')
    make_complete_modules(backup, 'old.js', 'old', digest)
    app = make_app(tmp_path, repo, fake_bin, runner=runner)
    app.install_dashboard_packages()
    assert (node_modules / 'old.js').read_text() == 'old'
    assert not (node_modules / 'partial.js').exists()
    assert not backup.exists()
    assert runner.calls == []
    assert 'Restored' in capsys.readouterr().out

    # Complete node_modules with the matching stamp: delete the leftover moved copy.
    shutil.rmtree(node_modules)
    make_complete_modules(node_modules, 'new.js', 'new', digest)
    make_complete_modules(backup, 'old.js', 'old', digest)
    app = make_app(tmp_path, repo, fake_bin, runner=runner)
    app.install_dashboard_packages()
    assert (node_modules / 'new.js').read_text() == 'new'
    assert not backup.exists()
    assert runner.calls == []
    assert 'Removed' in capsys.readouterr().out


def test_address_question_defaults_and_validation(tmp_path, repo, fake_bin, capsys):
    # Saved address is preselected when it is one of the current addresses.
    deploy.save_state({'address': '10.0.0.2'}, repo / 'gateway' / '.deploy.json')
    app = make_app(tmp_path, repo, fake_bin, answers=['10.0.0.2'],
                   addresses=lambda: [('en0', '192.168.8.1'), ('en1', '10.0.0.2')])
    assert app.ask_address() == '10.0.0.2'
    assert 'Laptop IPv4 on the hotspot [10.0.0.2]:' in app.prompter.prompts[0]
    assert deploy.load_state(repo / 'gateway' / '.deploy.json')['address'] == '10.0.0.2'

    # Saved address not in the list: fall back to hotspot.conf only when it is in the list.
    (repo / 'gateway' / 'tls' / 'hotspot.conf').write_text('listener 8883 192.168.8.1\n')
    deploy.save_state({'address': '172.16.0.5'}, repo / 'gateway' / '.deploy.json')
    app = make_app(tmp_path, repo, fake_bin, answers=['192.168.8.1'],
                   addresses=lambda: [('en0', '192.168.8.1'), ('en1', '10.0.0.2')])
    assert app.ask_address() == '192.168.8.1'
    assert '[192.168.8.1]' in app.prompter.prompts[0]

    # Neither candidate is in the list: no preselected answer; invalid input is rejected,
    # and a valid address missing from the listing is still accepted with a note.
    (repo / 'gateway' / 'tls' / 'hotspot.conf').unlink()
    deploy.save_state({'address': '172.16.0.5'}, repo / 'gateway' / '.deploy.json')
    app = make_app(tmp_path, repo, fake_bin,
                   answers=['127.0.0.1', '', '8.8.8.8'],
                   addresses=lambda: [('en0', '192.168.8.1'), ('en1', '10.0.0.2')])
    assert app.ask_address() == '8.8.8.8'
    assert '[' not in app.prompter.prompts[0].split(':')[0]
    output = capsys.readouterr().out
    assert '192.168.8.1' in output and 'en0' in output
    assert 'not one of the addresses currently listed' in output
    assert 'Invalid address' in output

    # No detected addresses: accept any valid host address.
    app = make_app(tmp_path, repo, fake_bin, answers=['192.168.50.1'], addresses=lambda: [])
    assert app.ask_address() == '192.168.50.1'


def test_address_parse_helpers():
    mac = 'lo0: flags=8049\n\tinet 127.0.0.1 netmask 0xff000000\nen0: flags=8863\n\tinet 192.168.8.1 netmask 0xffffff00 broadcast 192.168.8.255\n'
    assert deploy.parse_ifconfig(mac) == [('en0', '192.168.8.1')]
    linux = '2: enp0s3    inet 10.0.2.15/24 brd 10.0.2.255 scope global dynamic enp0s3\n1: lo    inet 127.0.0.1/8 scope host lo\n'
    assert deploy.parse_ip_addr(linux) == [('enp0s3', '10.0.2.15')]


def test_undo_hook_on_interrupt_error_and_success(tmp_path, repo, fake_bin, monkeypatch, capsys):
    undo_calls = []
    def interrupted(app):
        app.add_undo(lambda: undo_calls.append('interrupt'))
        raise KeyboardInterrupt
    monkeypatch.setattr(deploy, 'pair', interrupted)
    app = make_app(tmp_path, repo, fake_bin)
    assert app.run(['pair']) == 130
    output = capsys.readouterr().out
    assert undo_calls == ['interrupt']
    assert 'Pair boards' in output
    assert 'Traceback' not in output

    undo_calls.clear()
    def failing(app):
        app.add_undo(lambda: undo_calls.append('error'))
        raise RuntimeError('secret detail in message')
    monkeypatch.setattr(deploy, 'pair', failing)
    app = make_app(tmp_path, repo, fake_bin)
    assert app.run(['pair']) == 1
    captured = capsys.readouterr()
    assert undo_calls == ['error']
    assert 'RuntimeError' in captured.err
    assert 'secret detail' not in captured.out + captured.err
    assert 'Traceback' not in captured.out + captured.err

    undo_calls.clear()
    def successful(app):
        app.add_undo(lambda: undo_calls.append('success'))
        undo_calls.append('ran')
    monkeypatch.setattr(deploy, 'pair', successful)
    app = make_app(tmp_path, repo, fake_bin)
    assert app.run(['pair']) == 0
    assert undo_calls == ['ran']

    callbacks = []
    app = make_app(tmp_path, repo, fake_bin)
    remove = app.add_undo(lambda: callbacks.append('removed'))
    remove()
    app.add_undo(lambda: callbacks.append('kept'))
    app._run_undo()
    assert callbacks == ['kept']


def test_run_undo_ignores_sigint_and_restores_handler(tmp_path, repo, fake_bin, capsys):
    app = make_app(tmp_path, repo, fake_bin)
    previous = signal.getsignal(signal.SIGINT)
    calls = []

    def callback():
        calls.append('start')
        os.kill(os.getpid(), signal.SIGINT)
        calls.append('end')

    app.add_undo(lambda: calls.append('second'))
    app.add_undo(callback)
    app._run_undo()
    assert calls == ['start', 'end', 'second']
    assert signal.getsignal(signal.SIGINT) == previous

    calls.clear()
    app.add_undo(lambda: calls.append('thread'))
    worker = threading.Thread(target=app._run_undo)
    worker.start()
    worker.join()
    assert calls == ['thread']


def test_secrets_file_only_checked_for_existence(tmp_path, repo, fake_bin, capsys):
    secrets_h = repo / 'hw' / 'firmware' / 'include' / 'secrets.h'
    secrets_h.write_text('SECRET-SHOULD-NOT-APPEAR\n')
    app = make_app(tmp_path, repo, fake_bin, answers=['1', '', 'yes'], runner=Runner())
    assert app.run(['build']) == 0
    output = capsys.readouterr().out
    assert 'secrets.h' in output and 'USB settings override' in output
    assert 'SECRET-SHOULD-NOT-APPEAR' not in output


def test_main_arguments_and_errors(tmp_path, repo, fake_bin, capsys):
    app = make_app(tmp_path, repo, fake_bin)
    assert deploy.main(['bogus'], app=app) == 2
    assert 'Unknown choice' in capsys.readouterr().err
    assert deploy.main(['status'], app=app) == 0
    assert 'mosquitto: stopped' in capsys.readouterr().out

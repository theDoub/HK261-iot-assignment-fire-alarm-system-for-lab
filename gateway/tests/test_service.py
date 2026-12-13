"""Exercise the gateway's real callbacks and scheduler without MQTT sockets."""

import json
from dataclasses import replace

import pytest

from config import (
    TOPIC_ACTUATOR_CMD,
    TOPIC_COREIOT_ATTRIBUTES,
    TOPIC_COREIOT_CONNECT,
    TOPIC_COREIOT_DISCONNECT,
    TOPIC_COREIOT_RPC,
    TOPIC_GATEWAY_HEARTBEAT,
    TOPIC_NODE1_LWT,
)
from conftest import Harness


def test_telemetry_coalesces_new_samples_without_repeating_temperature(gateway):
    gateway.temperature()
    gateway.node2(smoke=101)
    gateway.tick(4.99)
    assert gateway.sensor_records == []
    gateway.tick(5)
    gateway.node2(smoke=102)
    gateway.tick(7)
    gateway.node2(smoke=103)
    assert gateway.sensor_records == [{"temperature": 42.5, "humidity": 55.0, "smoke": 101}]
    gateway.tick(10)
    gateway.tick(15)
    assert gateway.sensor_records == [
        {"temperature": 42.5, "humidity": 55.0, "smoke": 101}, {"smoke": 103},
    ]


@pytest.mark.parametrize("smoke_case", ["stale", "offline", "invalid"])
def test_telemetry_omits_unusable_smoke(gateway, smoke_case):
    gateway.presence(True)
    gateway.node2(smoke=-1 if smoke_case == "invalid" else 120)
    if smoke_case == "offline":
        gateway.presence(False)
    gateway.now = 15.01 if smoke_case == "stale" else 5
    gateway.temperature(humidity=None)
    gateway.tick(gateway.now)
    assert gateway.sensor_records == [{"temperature": 42.5}]


def test_telemetry_accepts_fresh_state_received_before_online_status(gateway):
    gateway.presence(False)
    gateway.node2(smoke=510)
    gateway.presence(True)
    gateway.tick(5)
    assert gateway.sensor_records == [{"smoke": 510}]


def test_telemetry_omits_stale_temperature(gateway):
    gateway.temperature()
    gateway.now = 30
    gateway.node2(smoke=540)
    gateway.tick(30)
    gateway.tick(35)
    assert gateway.sensor_records == [{"smoke": 540}]


def test_rpc_ack_is_matched_and_newer_command_supersedes_older(gateway):
    gateway.alarm(1)
    old = gateway.commands[-1]
    gateway.alarm(2, active=False)
    new = gateway.commands[-1]
    assert new["id"] != old["id"]
    assert gateway.replies == {1: {"success": False, "error": "Superseded by a newer command"}}
    gateway.ack(old, buzzerStatus=True, ledStatus=True)
    gateway.node2()
    gateway.ack(new, buzzerStatus=False, ledStatus=False)
    gateway.tick(9)
    assert gateway.commands == [old, new]
    assert len(gateway.cloud.bodies(TOPIC_COREIOT_RPC)) == 2
    assert gateway.replies[2] == {"success": True, "buzzerStatus": False, "ledStatus": False}


def test_rpc_times_out_at_four_seconds_and_late_ack_does_not_reply(gateway):
    gateway.alarm(1)
    command = gateway.commands[-1]
    gateway.tick(3.99)
    assert gateway.replies == {}
    gateway.tick(4)
    gateway.ack(command)
    assert len(gateway.cloud.bodies(TOPIC_COREIOT_RPC)) == 1
    assert gateway.replies == {1: {"success": False, "error": "Actuator ACK timeout"}}
    assert gateway.commands == [command]


def _muted_alarm(gateway):
    gateway.presence(True)
    gateway.alarm(1)
    gateway.node2(buzzer=True, led=True)
    gateway.ack(gateway.commands[-1])
    gateway.node2(led=True, muted=True)


def _assert_alarm_then_mute(commands):
    # One atomic setAlarm carries the mute, so a board ack cannot race a separate setBuzzer.
    assert [(cmd["method"], cmd["params"]) for cmd in commands] == [
        ("setAlarm", {"buzzerStatus": True, "ledStatus": True, "muted": True}),
    ]


def test_device_side_mute_is_restored_after_reboot(gateway):
    _muted_alarm(gateway)
    gateway.presence(False)
    gateway.presence(True)
    assert len(gateway.commands) == 1
    gateway.node2()
    gateway.tick(3)
    _assert_alarm_then_mute(gateway.commands[1:])
    gateway.node2(led=True, muted=True)
    for command in gateway.commands[1:]:
        gateway.ack(command)
    gateway.tick(6)
    gateway.tick(9)
    assert len(gateway.commands) == 2


def test_reconcile_restores_muted_alarm_when_offline_was_missed(gateway):
    _muted_alarm(gateway)
    gateway.local.disconnect()
    gateway.local.connect_ok()
    gateway.presence(True)  # Retained online, without a Node 2 offline message.
    assert len(gateway.commands) == 1
    gateway.node2()
    gateway.tick(3)
    _assert_alarm_then_mute(gateway.commands[1:])


def test_reconcile_on_online_uses_a_fresh_report(gateway):
    _muted_alarm(gateway)
    gateway.presence(False)
    gateway.node2()  # State and status can arrive in either order.
    assert len(gateway.commands) == 1
    gateway.presence(True)
    _assert_alarm_then_mute(gateway.commands[1:])


def test_gateway_restart_reloads_desired_alarm_and_mute(gateway, config):
    _muted_alarm(gateway)
    assert json.loads(config.state_file.read_text()) == {"alarm": [True, True], "muted": True, "revision": 0}
    restored = Harness(config)
    restored.presence(True)
    restored.node2()
    restored.tick(3)
    _assert_alarm_then_mute(restored.commands)
    assert not set(cmd["id"] for cmd in gateway.commands) & set(cmd["id"] for cmd in restored.commands)


@pytest.mark.parametrize("contents", [
    "{",
    '{"alarm":[1,true],"muted":true,"revision":0}',
    '{"alarm":[true,true],"muted":false,"revision":-1}',
])
def test_corrupt_state_is_ignored_and_warned(fake_mqtt, config, caplog, contents):
    config.state_file.write_text(contents)
    gateway = Harness(config)
    gateway.node2(buzzer=True, led=True)
    gateway.tick(3)
    assert gateway.commands == []
    assert "Ignoring unreadable gateway state file" in caplog.text


def test_reconcile_does_not_override_fallback_stale_state_or_pending_ack(gateway):
    gateway.alarm(1)
    gateway.node2(status="LOCAL_ALARM", muted=True, led=True)
    gateway.tick(6)
    assert len(gateway.commands) == 1
    gateway.tick(18)
    assert len(gateway.commands) == 1
    gateway.node2()
    gateway.tick(21)
    assert len(gateway.commands) == 2
    assert gateway.commands[-1]["method"] == "setAlarm"
    gateway.tick(24)
    assert len(gateway.commands) == 2


def test_reconcile_does_not_restore_from_stale_or_offline_normal_state(gateway):
    gateway.alarm(1)
    gateway.ack(gateway.commands[-1])
    gateway.node2()
    gateway.tick(15.01)
    assert len(gateway.commands) == 1
    gateway.presence(False)
    gateway.node2()
    gateway.tick(19)
    assert len(gateway.commands) == 1


def test_buzzer_on_clears_mute_and_updates_desired_alarm(gateway, config):
    gateway.rpc(1, "setAlarm", {"buzzerStatus": False, "ledStatus": True})
    gateway.ack(gateway.commands[-1])
    gateway.rpc(2, "setBuzzer", False)
    gateway.ack(gateway.commands[-1])
    gateway.rpc(3, "setBuzzer", True)
    gateway.ack(gateway.commands[-1])
    assert json.loads(config.state_file.read_text()) == {"alarm": [True, True], "muted": False, "revision": 0}
    gateway.node2()
    gateway.tick(3)
    assert len(gateway.commands) == 4
    assert gateway.commands[-1]["params"] == {"buzzerStatus": True, "ledStatus": True}


def test_disconnected_local_client_skips_publish_and_does_not_queue_commands(gateway):
    gateway.local.disconnect()
    gateway.alarm(1)
    gateway.tick(4)
    assert gateway.commands == []
    assert gateway.replies == {1: {"success": False, "error": "Actuator ACK timeout"}}
    gateway.local.connect_ok()
    gateway.presence(True)
    gateway.node2()
    gateway.tick(7)
    assert len(gateway.commands) == 1
    assert [(qos, retain) for name, _, qos, retain in gateway.local.published if name == TOPIC_ACTUATOR_CMD] == [(0, False)]


def test_heartbeat_stops_without_cloud_activity_even_if_connected(fake_mqtt, config):
    gateway = Harness(replace(config, heartbeat_interval_sec=1))
    gateway.tick(0)
    gateway.tick(12)
    gateway.tick(13)
    assert gateway.cloud.connected
    assert len(gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT)) == 2
    gateway.cloud.on_publish(gateway.cloud, None, 1, None, None)
    gateway.tick(14)
    assert len(gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT)) == 3
    gateway.now = 25
    gateway.cloud.receive("unrelated/topic", b"anything")
    gateway.tick(26)
    assert len(gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT)) == 4


def test_tokenless_gateway_never_heartbeats(fake_mqtt, config):
    gateway = Harness(replace(config, coreiot_gateway_token=""))
    gateway.service.coreiot.start()
    gateway.tick(0)
    gateway.tick(5)
    assert gateway.cloud.events == []
    assert gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT) == []


def test_non_object_rpc_is_rejected_without_interrupting_later_messages(gateway, caplog):
    gateway.cloud.receive(TOPIC_COREIOT_RPC, [1, 2])
    assert gateway.commands == []
    assert "expected an object" in caplog.text
    gateway.alarm(1)
    assert len(gateway.commands) == 1


def test_cloud_reconnect_registers_children_then_republishes_current_health(gateway, config):
    gateway.cloud.disconnect()
    gateway.local.receive(TOPIC_NODE1_LWT, b"Online")
    gateway.presence(True)
    gateway.tick(30)
    gateway.cloud.published.clear()
    gateway.cloud.connect_ok()
    assert [name for name, *_ in gateway.cloud.published] == [
        TOPIC_COREIOT_CONNECT, TOPIC_COREIOT_CONNECT, TOPIC_COREIOT_ATTRIBUTES, TOPIC_COREIOT_ATTRIBUTES,
    ]
    assert gateway.cloud.bodies(TOPIC_COREIOT_ATTRIBUTES) == [
        {config.sensor_device_name: {"tempSensorFault": True, "node1Online": True}},
        {config.actuator_device_name: {"node2Online": True}},
    ]


def test_temperature_fault_starts_at_boot_and_recovery_is_published(gateway, config):
    gateway.cloud.published.clear()

    def fault_bodies():
        return [body for body in gateway.cloud.bodies(TOPIC_COREIOT_ATTRIBUTES)
                if "tempSensorFault" in body.get(config.sensor_device_name, {})]

    gateway.tick(29.99)
    assert fault_bodies() == []
    gateway.tick(30)
    gateway.temperature()
    assert gateway.service.state.snapshot()["node1"]["sensorFault"] is True
    gateway.tick(30.1)
    gateway.tick(31)
    assert fault_bodies() == [
        {config.sensor_device_name: {"tempSensorFault": True}},
        {config.sensor_device_name: {"tempSensorFault": False}},
    ]


def test_mqtt_credentials_keepalive_and_graceful_stop(fake_mqtt, config):
    gateway = Harness(replace(config, local_mqtt_username="fixture-user", local_mqtt_password="fixture-password"))
    assert gateway.local.credentials == ("fixture-user", "fixture-password")
    assert Harness(config).local.credentials is None
    gateway.service.coreiot.start()
    assert ("connect_async", config.coreiot_host, config.coreiot_port, 10) in gateway.cloud.events
    gateway.cloud.events.clear()
    gateway.service.coreiot.stop()
    assert gateway.cloud.events == [
        ("publish", TOPIC_COREIOT_DISCONNECT), ("publish", TOPIC_COREIOT_DISCONNECT),
        ("wait_for_publish", 0.5), ("wait_for_publish", 0.5), ("disconnect",), ("loop_stop",),
    ]
    assert gateway.cloud.bodies(TOPIC_COREIOT_DISCONNECT) == [
        {"device": config.sensor_device_name}, {"device": config.actuator_device_name},
    ]
    gateway.local.events.clear()
    gateway.service.local.stop()
    assert gateway.local.events == [("disconnect",), ("loop_stop",)]

def test_repeated_cloud_revision_acknowledges_without_resending_or_unmuting(gateway):
    params = {"buzzerStatus": True, "ledStatus": True, "revision": 1_000}
    gateway.rpc(1, "setAlarm", params)
    gateway.ack(gateway.commands[-1])
    gateway.node2(buzzer=True, led=True)
    gateway.rpc(2, "setBuzzer", False)  # A local mute through the legacy method.
    gateway.ack(gateway.commands[-1])
    gateway.node2(led=True, muted=True)
    gateway.rpc(3, "setAlarm", params)  # The cloud repeats the applied revision.
    assert len(gateway.commands) == 2
    assert gateway.replies[3] == {"success": True, "buzzerStatus": False, "ledStatus": True}
    gateway.tick(12)
    assert len(gateway.commands) == 2


def test_older_revision_is_acknowledged_stale_and_never_delivered(gateway):
    gateway.rpc(1, "setAlarm", {"buzzerStatus": True, "ledStatus": True, "revision": 2_000})
    gateway.ack(gateway.commands[-1])
    gateway.rpc(2, "setAlarm", {"buzzerStatus": False, "ledStatus": False, "revision": 1_999})
    assert len(gateway.commands) == 1
    assert gateway.replies[2] == {
        "success": False, "stale": True, "revision": 1_999, "error": "Stale revision ignored",
    }
    gateway.node2()
    gateway.tick(6)
    assert gateway.commands[-1]["params"] == {"buzzerStatus": True, "ledStatus": True}


def test_revision_survives_restart_and_old_cloud_clear_is_ignored(gateway, config):
    gateway.rpc(1, "setAlarm", {"buzzerStatus": True, "ledStatus": True, "revision": 3_000})
    gateway.ack(gateway.commands[-1])
    restored = Harness(config)
    restored.presence(True)
    restored.rpc(1, "setAlarm", {"buzzerStatus": False, "ledStatus": False, "revision": 2_999})
    assert restored.replies[1]["stale"] is True
    assert restored.commands == []
    restored.node2()
    restored.tick(3)
    assert restored.commands[-1]["params"] == {"buzzerStatus": True, "ledStatus": True}


def test_legacy_set_alarm_without_revision_still_controls_the_board(gateway):
    gateway.rpc(1, "setAlarm", {"buzzerStatus": True, "ledStatus": True})
    assert gateway.commands[-1]["params"] == {"buzzerStatus": True, "ledStatus": True}
    gateway.ack(gateway.commands[-1], buzzerStatus=True, ledStatus=True)
    assert gateway.replies[1] == {"success": True, "buzzerStatus": True, "ledStatus": True}


def test_repeated_sample_id_after_a_command_does_not_republish_smoke(gateway):
    gateway.presence(True)
    gateway.node2(smoke=310, sample_id="boot-1")
    gateway.tick(5)
    gateway.alarm(1)
    gateway.ack(gateway.commands[-1])
    gateway.node2(smoke=310, sample_id="boot-1")  # Actuator-only republish of the same ADC cycle.
    gateway.tick(10)
    gateway.node2(smoke=330, sample_id="boot-2")
    gateway.tick(15)
    assert gateway.sensor_records == [{"smoke": 310}, {"smoke": 330}]


def test_sensor_record_carries_sample_timestamp_and_channel_valid_attributes(gateway):
    gateway.presence(True)
    gateway.temperature()
    gateway.node2(smoke=250)
    gateway.tick(5)
    assert gateway.sensor_records == [{"temperature": 42.5, "humidity": 55.0, "smoke": 250}]
    assert all(isinstance(ts, int) and ts > 0 for ts in gateway.sensor_timestamps)
    assert gateway.sensor_attributes == [{"tempValid": True, "smokeValid": True}]
    gateway.now = 20.01
    gateway.tick(20.01)
    assert gateway.sensor_attributes[-1] == {"tempValid": False, "smokeValid": False}
    assert gateway.sensor_records == [{"temperature": 42.5, "humidity": 55.0, "smoke": 250}]

def test_repeat_while_board_offline_reports_pending_and_keeps_mute(gateway, config):
    params = {"buzzerStatus": True, "ledStatus": True, "revision": 500}
    gateway.rpc(1, "setAlarm", params)
    gateway.ack(gateway.commands[-1], buzzerStatus=True, ledStatus=True)
    gateway.node2(buzzer=True, led=True)
    gateway.rpc(2, "setBuzzer", False)
    gateway.ack(gateway.commands[-1], buzzerStatus=False, ledStatus=True)
    gateway.presence(False)
    commands = len(gateway.commands)
    gateway.rpc(3, "setAlarm", params)
    assert gateway.replies[3] == {
        "success": False, "pending": True, "revision": 500, "error": "Actuator outputs not confirmed yet",
    }
    assert len(gateway.commands) == commands
    assert json.loads(config.state_file.read_text())["muted"] is True


def test_repeat_while_ack_is_pending_does_not_supersede_or_resend(gateway):
    params = {"buzzerStatus": True, "ledStatus": True, "revision": 700}
    gateway.rpc(1, "setAlarm", params)  # Command is sent, no board report yet.
    gateway.rpc(2, "setAlarm", params)
    assert len(gateway.commands) == 1
    assert gateway.replies[2] == {
        "success": False, "pending": True, "revision": 700, "error": "Actuator outputs not confirmed yet",
    }
    assert 1 not in gateway.replies  # The pending command was not superseded.
    gateway.ack(gateway.commands[-1], buzzerStatus=True, ledStatus=True)
    assert gateway.replies[1] == {"success": True, "buzzerStatus": True, "ledStatus": True}


def test_repeat_with_differing_observation_reconciles_the_mute(gateway):
    gateway.presence(True)
    params = {"buzzerStatus": True, "ledStatus": True, "revision": 800}
    gateway.rpc(1, "setAlarm", params)
    gateway.ack(gateway.commands[-1])
    gateway.node2(buzzer=True, led=True)
    gateway.rpc(2, "setBuzzer", False)
    gateway.ack(gateway.commands[-1])
    gateway.node2(led=True, muted=True)
    gateway.node2(buzzer=True, led=True)  # Board reports the buzzer back on, mute lost.
    gateway.rpc(3, "setAlarm", params)
    assert gateway.replies[3]["pending"] is True
    assert gateway.commands[-1]["params"] == {"buzzerStatus": True, "ledStatus": True, "muted": True}

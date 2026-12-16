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
    TOPIC_GATEWAY_LOCAL,
    TOPIC_NODE1_LWT,
    TOPIC_NODE1_SENSOR,
    TOPIC_NODE2_STATE,
)
from conftest import Harness


def test_telemetry_coalesces_new_samples_without_repeating_temperature(gateway):
    gateway.sensor(101)
    gateway.tick(4.99)
    assert gateway.sensor_records == []
    gateway.tick(5)
    gateway.sensor(102, aht_ms=0)
    gateway.tick(7)
    gateway.sensor(103, aht_ms=0)
    assert gateway.sensor_records == [{"temperature": 42.5, "humidity": 55.0, "smoke": 101}]
    gateway.tick(10)
    gateway.tick(15)
    assert gateway.sensor_records == [
        {"temperature": 42.5, "humidity": 55.0, "smoke": 101}, {"smoke": 103},
    ]


def test_saturation_reaches_detection_without_a_fake_voltage_or_temperature(gateway):
    gateway.sensor(2189, temp=None)
    gateway.sensor("saturated", temp=None)
    gateway.tick(5)
    assert gateway.sensor_records == [{"smokeFault": "saturated"}]
    assert gateway.sensor_attributes[-1] == {"tempValid": False, "smokeValid": False}
    gateway.tick(10)
    assert gateway.sensor_records == [{"smokeFault": "saturated"}]
    gateway.sensor("saturated", temp=27.9)
    gateway.tick(15)
    assert gateway.sensor_records[-1] == {"temperature": 27.9, "humidity": 55.0, "smokeFault": "saturated"}


@pytest.mark.parametrize("fault", ["warming", "invalid"])
def test_fault_cancels_pending_smoke_but_preserves_aht(gateway, fault):
    gateway.sensor(450)
    gateway.sensor(fault)
    gateway.tick(5)
    assert gateway.sensor_records == [{"temperature": 42.5, "humidity": 55.0}]
    assert gateway.sensor_attributes[-1] == {"tempValid": True, "smokeValid": False}
    gateway.sensor(510, temp=None)
    gateway.tick(10)
    assert gateway.sensor_records[-1] == {"smoke": 510}
    assert gateway.sensor_attributes[-1] == {"tempValid": False, "smokeValid": True}


def test_smoke_expires_independently_of_temperature_and_actuator(gateway):
    gateway.sensor()
    gateway.now = 15.01
    gateway.node2()
    gateway.tick(gateway.now)
    assert gateway.sensor_records == [{"temperature": 42.5, "humidity": 55.0}]
    assert gateway.service.state.snapshot()["node1"]["smoke"] is None
    gateway.presence(False)
    gateway.sensor(510, temp=None)
    gateway.tick(21)
    assert gateway.sensor_records[-1] == {"smoke": 510}


def test_offline_clears_both_channels_without_forgetting_identifiers(gateway):
    gateway.sensor(seq=1)
    gateway.local.receive(TOPIC_NODE1_LWT, b"Offline")
    assert gateway.sensor_attributes[-1] == {"node1Online": False, "tempValid": False, "smokeValid": False}
    gateway.local.receive(TOPIC_NODE1_LWT, b"Online")
    gateway.sensor(seq=1)
    node = gateway.service.state.snapshot()["node1"]
    assert node["smoke"] is node["temperature"] is node["humidity"] is None
    gateway.tick(5)
    assert gateway.sensor_records == []
    gateway.sensor(510, seq=2, aht_ms=0)
    gateway.tick(10)
    assert gateway.sensor_records == [{"smoke": 510}]


def test_retained_snapshot_cannot_restore_readings(gateway):
    from types import SimpleNamespace

    payload = {"Fire": {"v": 1, "boot": "7ab032cf", "seq": 42, "ms": 42000, "smoke": 420}}
    message = SimpleNamespace(topic=TOPIC_NODE1_SENSOR, payload=json.dumps(payload).encode(), retain=True)
    gateway.local.on_message(gateway.local, None, message)
    gateway.tick(5)
    assert gateway.sensor_records == []
    assert not gateway.service.state.snapshot()["node1"]["online"]


def test_aht_expiry_accounts_for_sender_age_and_wrap(gateway):
    gateway.sensor(510, ms=1000, aht_ms=2**32 - 24000)
    gateway.tick(5)
    assert gateway.sensor_records == [{"smoke": 510}]
    assert gateway.service.state.snapshot()["node1"]["sensorFault"]
    gateway.sensor(520, ms=6000, aht_ms=5000)
    gateway.tick(10)
    assert gateway.sensor_records[-1]["temperature"] == 42.5


def test_repeated_aht_does_not_refresh_age_or_change_the_measurement(gateway):
    gateway.sensor()
    gateway.tick(5)
    gateway.now = 25
    gateway.sensor(540, aht_ms=0, temp=50)
    assert gateway.service.state.snapshot()["node1"]["temperature"] == 42.5
    gateway.tick(30)
    node = gateway.service.state.snapshot()["node1"]
    assert node["temperature"] is None and node["sensorFault"]
    assert node["lastSeenAgoSec"] == 5
    assert gateway.sensor_records[-1] == {"smoke": 540}


def test_counter_wrap_reboot_and_late_frames(gateway):
    gateway.sensor(310, seq=2**32 - 1, ms=2**32 - 1)
    gateway.tick(5)
    gateway.sensor(311, seq=0)
    gateway.sensor(999, seq=2**32 - 1)
    gateway.tick(10)
    gateway.sensor(312, seq=0, boot="00001111", ms=5000)
    gateway.sensor(999, seq=1)
    gateway.tick(15)
    assert [record["smoke"] for record in gateway.sensor_records] == [310, 311, 312]
    assert all("temperature" in record for record in gateway.sensor_records)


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
    assert json.loads(config.state_file.read_text()) == {"alarm": [True, True], "muted": True, "revision": 0, "dismissedRevision": 0}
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
    assert json.loads(config.state_file.read_text()) == {"alarm": [True, True], "muted": False, "revision": 0, "dismissedRevision": 0}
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


def test_cloud_loss_switches_to_local_heartbeat_and_recovery_restores_the_shared_topic(fake_mqtt, config):
    gateway = Harness(replace(config, heartbeat_interval_sec=1))
    gateway.tick(0)
    assert gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT) == [1]
    assert gateway.local.bodies(TOPIC_GATEWAY_LOCAL) == []
    gateway.cloud.disconnect()
    gateway.tick(1)
    gateway.tick(2)
    assert gateway.local.bodies(TOPIC_GATEWAY_LOCAL) == [1, 1]
    assert gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT) == [1]
    gateway.cloud.connect_ok()
    gateway.tick(3)
    assert gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT) == [1, 1]
    assert gateway.local.bodies(TOPIC_GATEWAY_LOCAL) == [1, 1]
    # Both topics keep the shared non-retained '1' payload.
    heartbeats = {(name, payload.decode() if isinstance(payload, bytes) else payload, qos, retain)
                  for name, payload, qos, retain in gateway.local.published
                  if name in (TOPIC_GATEWAY_HEARTBEAT, TOPIC_GATEWAY_LOCAL)}
    assert heartbeats == {(TOPIC_GATEWAY_HEARTBEAT, "1", 0, False), (TOPIC_GATEWAY_LOCAL, "1", 0, False)}


def test_dismissal_hides_cloud_detection_until_a_new_revision(gateway):
    on = {"buzzerStatus": True, "ledStatus": True, "revision": 100}
    gateway.rpc(1, "setAlarm", on)
    gateway.tick(0)
    gateway.service.dismiss()
    gateway.tick(5)
    gateway.tick(10)
    assert gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT) == [1]
    assert gateway.local.bodies(TOPIC_GATEWAY_LOCAL) == [1, 1]
    gateway.rpc(2, "setAlarm", dict(on, revision=101))
    gateway.tick(15)
    assert gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT) == [1, 1]
    assert gateway.local.bodies(TOPIC_GATEWAY_LOCAL) == [1, 1]


@pytest.mark.parametrize("value,reported", [(True, True), (False, False), (1, None), ("yes", None), (None, None)])
def test_cloud_detection_ready_attribute_needs_a_reporting_board(gateway, config, value, reported):
    gateway.local.receive(TOPIC_NODE2_STATE, {
        "buzzerStatus": False, "ledStatus": False, "fireStatus": "NORMAL", "muted": False,
        "gatewayOnline": True, "cloudDetectionReady": value,
    })
    attributes = gateway.cloud.bodies(TOPIC_COREIOT_ATTRIBUTES)[-1][config.actuator_device_name]
    assert attributes.get("cloudDetectionReady") is reported
    assert gateway.service.state.snapshot()["node2"]["cloudDetectionReady"] is reported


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
    gateway.sensor()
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


def test_duplicate_snapshot_and_actuator_republish_do_not_repeat_smoke(gateway):
    gateway.presence(True)
    gateway.sensor(310, seq=1, temp=None)
    gateway.tick(5)
    gateway.alarm(1)
    gateway.ack(gateway.commands[-1])
    gateway.node2(buzzer=True, led=True)
    gateway.sensor(310, seq=1, temp=None)
    gateway.tick(10)
    gateway.sensor(330, seq=2, temp=None)
    gateway.tick(15)
    assert gateway.sensor_records == [{"smoke": 310}, {"smoke": 330}]


def test_sensor_record_carries_sample_timestamp_and_channel_valid_attributes(gateway):
    gateway.presence(True)
    gateway.sensor(250)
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


def test_unresolved_dismissal_allows_local_fallback_until_new_revision(gateway):
    on = {"buzzerStatus": True, "ledStatus": True, "revision": 100}
    gateway.rpc(1, "setAlarm", on)
    gateway.tick(0)
    gateway.service.dismiss()
    for tick in (5, 10, 15, 20):
        gateway.rpc(tick, "setAlarm", on)
        gateway.sensor(2189, temp=27.9)
        gateway.tick(tick)
        assert gateway.replies[tick]["dismissed"] is True
        assert gateway.sensor_records[-1]["smoke"] == 2189
    assert gateway.local.bodies(TOPIC_GATEWAY_LOCAL) == [1, 1, 1, 1]
    assert len(gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT)) == 1

    gateway.rpc(21, "setAlarm", dict(on, buzzerStatus=False, ledStatus=False, revision=101))
    gateway.tick(25)
    assert len(gateway.local.bodies(TOPIC_GATEWAY_HEARTBEAT)) == 2


def test_dismiss_rpc_repeat_and_new_episode(gateway):
    on = {"buzzerStatus": True, "ledStatus": True, "revision": 100}
    gateway.rpc(1, "setAlarm", on)
    gateway.node2(True, True)
    gateway.ack(gateway.commands[-1], buzzerStatus=True, ledStatus=True)
    gateway.rpc(2, "dismissAlarm", {"ignored": True})
    dismiss = gateway.commands[-1]
    assert dismiss["method"] == "dismissAlarm" and dismiss["params"] == {}
    assert 2 not in gateway.replies
    assert gateway.sensor_records[-1] == {"dismissedRevision": 100}
    assert gateway.sensor_timestamps[-1] is None
    gateway.node2(dismissed=True)
    gateway.ack(dismiss, buzzerStatus=False, ledStatus=False)
    assert gateway.replies[2] == {"success": True, "buzzerStatus": False, "ledStatus": False}
    count = len(gateway.commands)
    gateway.rpc(3, "setAlarm", on)
    assert len(gateway.commands) == count
    assert gateway.replies[3] == {"success": False, "dismissed": True, "revision": 100,
                                   "error": "Alarm already dismissed"}
    gateway.rpc(4, "setAlarm", dict(on, buzzerStatus=False, ledStatus=False, revision=101))
    assert len(gateway.commands) == count
    assert gateway.replies[4]["success"] is True
    sent = len(gateway.sensor_records)
    gateway.rpc(5, "setAlarm", on)
    assert len(gateway.sensor_records) == sent
    assert gateway.replies[5]["dismissed"] is True
    gateway.rpc(6, "setAlarm", dict(on, revision=102))
    assert gateway.commands[-1]["method"] == "setAlarm"
    assert gateway.service.state.desired_outputs() == (True, True, False)


def test_stale_replay_retries_only_the_outstanding_dismissal(gateway):
    active = {"buzzerStatus": True, "ledStatus": True, "revision": 100}
    gateway.rpc(1, "setAlarm", active)
    gateway.service.dismiss()
    sent = len(gateway.sensor_records)
    gateway.rpc(2, "setAlarm", dict(active, revision=99))
    assert gateway.sensor_records[sent:] == [{"dismissedRevision": 100}]


def test_dismiss_rpc_timeout_and_empty_dismiss(gateway):
    before = gateway.service.state.desired_outputs()
    gateway.rpc(1, "dismissAlarm", {})
    assert gateway.sensor_records == []
    assert gateway.service.state.desired_outputs() == before
    gateway.tick(5)
    assert gateway.replies[1] == {"success": False, "error": "Actuator ACK timeout"}


def test_board_dismissal_edge_and_reboot(gateway):
    on = {"buzzerStatus": True, "ledStatus": True, "revision": 100}
    gateway.rpc(1, "setAlarm", on)
    gateway.node2(dismissed=True)
    assert gateway.service.state.desired_outputs() == (True, True, False)
    gateway.ack(gateway.commands[-1])
    gateway.node2(dismissed=True)
    assert gateway.service.state.desired_outputs() == (True, True, False)
    gateway.node2(True, True, dismissed=False)
    gateway.node2(dismissed=True)
    assert gateway.service.state.desired_outputs() == (False, False, False)
    assert gateway.sensor_records[-1] == {"dismissedRevision": 100}
    gateway.rpc(2, "setAlarm", dict(on, revision=101))
    gateway.ack(gateway.commands[-1])
    count = len(gateway.sensor_records)
    gateway.node2(dismissed=True)
    assert len(gateway.sensor_records) == count
    assert gateway.service.state.desired_outputs() == (True, True, False)
    gateway.node2(dismissed=False)
    gateway.tick(3)
    assert gateway.commands[-1]["method"] == "setAlarm"
    assert gateway.commands[-1]["params"]["buzzerStatus"] is True


def test_dismiss_reconnect_and_local_offline_reconciliation(gateway):
    gateway.rpc(1, "setAlarm", {"buzzerStatus": True, "ledStatus": True, "revision": 100})
    gateway.ack(gateway.commands[-1])
    gateway.node2(True, True)
    gateway.cloud.disconnect()
    gateway.local.disconnect()
    result = gateway.service.dismiss()
    assert result["queued"] is False
    gateway.cloud.connect_ok()
    assert gateway.sensor_records[-1] == {"dismissedRevision": 100}
    gateway.local.connect_ok()
    gateway.node2(True, True, status="LOCAL_ALARM")
    gateway.presence(True)
    count = len(gateway.commands)
    gateway.tick(3)
    assert len(gateway.commands) == count
    gateway.node2(True, True, status="FIRE_ALARM")
    gateway.tick(6)
    assert gateway.commands[-1]["params"] == {"buzzerStatus": False, "ledStatus": False}


def test_board_dismissal_on_first_report_after_restart(fake_mqtt, config):
    from conftest import Harness
    gateway = Harness(config)
    gateway.rpc(1, "setAlarm", {"buzzerStatus": True, "ledStatus": True, "revision": 100})
    restarted = Harness(config)
    restarted.node2(dismissed=True)
    assert restarted.service.state.desired_outputs() == (False, False, False)
    assert restarted.sensor_records[-1] == {"dismissedRevision": 100}
    again = Harness(config)
    assert again.service.state.is_dismissed_revision(100)
    assert again.sensor_records[-1] == {"dismissedRevision": 100}

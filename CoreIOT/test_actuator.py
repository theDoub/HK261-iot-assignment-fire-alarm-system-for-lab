import unittest
import json
import threading
from types import SimpleNamespace

from actuator_simulator import actuator_values, apply_command
from gateway_simulator import ACTUATOR_DEVICE, SENSOR_DEVICE, RPC_TOPIC, TELEMETRY_TOPIC, GatewaySimulator, handle_rpc


class ActuatorTest(unittest.TestCase):
    def test_alarm_retries_preserve_mute_until_next_alarm(self):
        off = {'buzzerStatus': False, 'ledStatus': False}
        on = {'buzzerStatus': True, 'ledStatus': True}
        muted = {'buzzerStatus': False, 'ledStatus': True}
        state = off.copy()
        revision = 1796680015000

        def alarm(outputs, version):
            request = {'id': 1, 'method': 'setAlarm', 'params': {**outputs, 'revision': version}}
            reply, _ = handle_rpc(state, {'device': ACTUATOR_DEVICE, 'data': request})
            return reply['data']

        self.assertEqual(alarm(on, revision), {'success': True, **on})
        apply_command(state, {'method': 'setBuzzer', 'params': False})
        self.assertEqual(alarm(on, revision), {'success': True, **muted})
        self.assertEqual(actuator_values(state), muted)
        self.assertEqual(alarm(off, revision + 1), {'success': True, **off})
        self.assertFalse(alarm(on, revision)['success'])
        self.assertEqual(actuator_values(state), off)
        self.assertEqual(alarm(on, revision + 2), {'success': True, **on})
        self.assertEqual(apply_command(state, {'method': 'setAlarm', 'params': off}),
                         {'success': True, **off})


    def test_dismiss_and_new_revision(self):
        state = {'buzzerStatus': False, 'ledStatus': False}
        on = {'buzzerStatus': True, 'ledStatus': True, 'revision': 100}
        self.assertTrue(apply_command(state, {'method': 'setAlarm', 'params': on})['success'])
        self.assertFalse(apply_command(state, {'method': 'dismissAlarm', 'params': False})['success'])
        self.assertEqual(apply_command(state, {'method': 'dismissAlarm', 'params': {}}),
                         {'success': True, 'buzzerStatus': False, 'ledStatus': False})
        self.assertEqual(apply_command(state, {'method': 'setAlarm', 'params': on}),
                         {'success': False, 'dismissed': True, 'revision': 100, 'error': 'Alarm already dismissed'})
        self.assertEqual(actuator_values(state), {'buzzerStatus': False, 'ledStatus': False})
        self.assertTrue(apply_command(state, {'method': 'setAlarm', 'params': {**on, 'revision': 101}})['success'])
        self.assertEqual(actuator_values(state), {'buzzerStatus': True, 'ledStatus': True})

    def test_gateway_dismissal_publish_order(self):
        sim = GatewaySimulator.__new__(GatewaySimulator)
        sim.lock = threading.Lock()
        sim.state = {'buzzerStatus': True, 'ledStatus': True, '_revision': 100}
        published = []
        sim._publish = lambda topic, payload: published.append((topic, payload))
        def send(method, params):
            request = {'device': ACTUATOR_DEVICE, 'data': {'id': 1, 'method': method, 'params': params}}
            sim._on_message(None, None, SimpleNamespace(payload=json.dumps(request)))
        send('dismissAlarm', {})
        self.assertEqual([item[0] for item in published], [TELEMETRY_TOPIC, TELEMETRY_TOPIC, RPC_TOPIC])
        self.assertEqual(published[0][1][ACTUATOR_DEVICE][0]['values'],
                         {'buzzerStatus': False, 'ledStatus': False})
        self.assertEqual(published[1][1][SENSOR_DEVICE][0]['values'], {'dismissedRevision': 100})
        published.clear()
        send('setAlarm', {'buzzerStatus': True, 'ledStatus': True, 'revision': 100})
        self.assertEqual([item[0] for item in published], [TELEMETRY_TOPIC, RPC_TOPIC])
        self.assertEqual(published[0][1][SENSOR_DEVICE][0]['values'], {'dismissedRevision': 100})
        self.assertTrue(published[1][1]['data']['dismissed'])
        published.clear()
        sim.state = {'buzzerStatus': False, 'ledStatus': False}
        send('dismissAlarm', {})
        self.assertEqual([item[0] for item in published], [TELEMETRY_TOPIC, RPC_TOPIC])


if __name__ == '__main__':
    unittest.main()

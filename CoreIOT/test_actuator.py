import unittest

from actuator_simulator import actuator_values, apply_command
from gateway_simulator import ACTUATOR_DEVICE, handle_rpc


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


if __name__ == '__main__':
    unittest.main()

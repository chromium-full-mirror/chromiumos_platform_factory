#!/usr/bin/env python3
# Copyright 2026 The ChromiumOS Authors
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

from typing import List
import unittest
from unittest import mock

from cros.factory.test.i18n import _
from cros.factory.test.pytests import touchscreen
from cros.factory.test import state
from cros.factory.test import test_ui
from cros.factory.test.utils import evdev_utils
from cros.factory.test.utils import touch_monitor
from cros.factory.utils import sync_utils
from cros.factory.utils import time_utils
from cros.factory.utils import type_utils


def _MakeArgs(**overrides) -> touchscreen.TouchscreenTestArgs:
  args = touchscreen.TouchscreenTestArgs()
  args.x_segments = 5
  args.y_segments = 5
  args.retries = 5
  args.demo_interval_ms = 150
  args.stylus = False
  args.e2e_mode = False
  args.spiral_mode = True
  args.device_filter = None
  args.hover_mode = False
  args.timeout_secs = 20
  args.angle_compensation = touch_monitor.AngleCompensation.angle_0
  for key, value in overrides.items():
    setattr(args, key, value)
  return args


_MTState = touch_monitor.MultiTouchMonitor.State
_STState = touch_monitor.SingleTouchMonitor.State


def _MakeMultiTouchState(num_fingers=0, btn_touch=False):
  touch_state = _MTState()
  touch_state.num_fingers = num_fingers
  touch_state.keys = {
      touchscreen.ecodes.BTN_TOUCH: btn_touch
  }
  return touch_state


def _MakeSingleTouchState(keys=None):
  stylus_state = _STState()
  stylus_state.keys = keys or {}
  return stylus_state


class TouchscreenTestUnitTest(unittest.TestCase):

  def setUp(self):
    self.mock_state = mock.MagicMock()
    self.mock_state.DeviceGetDisplayInfo.return_value = [
        {
            'id': 'internal-0',
            'isInternal': True
        },
        {
            'id': 'external-1',
            'isInternal': False
        },
    ]
    self.mock_get_state = mock.patch.object(
        state, 'GetInstance', return_value=self.mock_state).start()
    self.mock_find_device = mock.patch.object(evdev_utils, 'FindDevice').start()
    self.mock_reopen = mock.patch.object(evdev_utils, 'DeviceReopen',
                                         side_effect=lambda dev: dev).start()
    self.mock_dispatcher_cls = mock.patch.object(
        evdev_utils, 'InputDeviceDispatcher').start()
    self.mock_dispatcher = self.mock_dispatcher_cls.return_value
    self.mock_mt_monitor_cls = mock.patch.object(touch_monitor,
                                                 'MultiTouchMonitor').start()
    self.mock_st_monitor_cls = mock.patch.object(touch_monitor,
                                                 'SingleTouchMonitor').start()
    self.mock_ts_monitor_cls = mock.patch.object(touchscreen,
                                                 'TouchscreenMonitor').start()
    self.mock_stylus_monitor_cls = mock.patch.object(touchscreen,
                                                     'StylusMonitor').start()
    self.addCleanup(mock.patch.stopall)

    self.test = touchscreen.TouchscreenTest()
    self.test.args = _MakeArgs()
    self.ui = mock.create_autospec(test_ui.StandardUI, instance=True)
    self.frontend_proxy = mock.MagicMock()
    self.ui.InitJSTestObject.return_value = self.frontend_proxy
    type_utils.LazyProperty.Override(self.test, 'ui', self.ui)
    mock.patch.object(self.test, 'Sleep').start()
    mock.patch.object(self.test, 'WaitTaskEnd').start()

  def testE2EModeDoesNotGrabOrUngrab(self):
    self.test.args = _MakeArgs(e2e_mode=True)

    self.test.setUp()
    self.test.runTest()
    self.test.tearDown()

    self.mock_find_device.assert_not_called()
    self.mock_reopen.assert_not_called()
    self.mock_mt_monitor_cls.assert_not_called()
    self.mock_st_monitor_cls.assert_not_called()
    self.mock_dispatcher_cls.assert_not_called()
    self.ui.SetHTML.assert_not_called()
    self.ui.InitJSTestObject.assert_called_once_with('TouchscreenTest', 5, 5, 5,
                                                     150, True, True)
    self.ui.StartCountdownTimer.assert_called_once_with(
        20, self.frontend_proxy.FailTest)
    self.mock_state.DeviceSetDisplayProperties.assert_has_calls([
        mock.call('internal-0', {
            'rotation': 0
        }),
        mock.call('internal-0', {
            'rotation': -1
        }),
    ])

  def testTouchscreenGrabsBeforeUIAndWaitsForIdleBeforeGrabAndUngrab(self):
    events: List[str] = []
    device = mock.MagicMock()
    reopened_device = mock.MagicMock()
    self.mock_find_device.return_value = device

    def _RecordReopen(dev):
      self.assertIs(dev, device)
      events.append('reopen')
      return reopened_device

    self.mock_reopen.side_effect = _RecordReopen
    reopened_device.grab.side_effect = lambda: events.append('grab')
    reopened_device.ungrab.side_effect = lambda: events.append('ungrab')
    self.ui.SetHTML.side_effect = lambda *args, **kwargs: events.append(
        'set_html')
    self.ui.InitJSTestObject.side_effect = lambda *args: (events.append(
        'init_ui'), self.frontend_proxy)[1]
    self.mock_dispatcher.StartDaemon.side_effect = lambda: events.append(
        'start_daemon')
    self.mock_dispatcher.Close.side_effect = lambda: events.append(
        'close_dispatcher')

    # Active finger before grab clears on second poll; active finger at pass
    # time clears on second poll before ungrab.
    poll_states = iter([
        _MakeMultiTouchState(num_fingers=1),
        _MakeMultiTouchState(num_fingers=0),
        _MakeMultiTouchState(num_fingers=1),
        _MakeMultiTouchState(num_fingers=0),
    ])

    def _MakeMonitor(unused_dev):
      next_state = next(poll_states)
      events.append(f'poll:{next_state.num_fingers}')
      monitor = mock.MagicMock()
      monitor.GetState.return_value = next_state
      return monitor

    self.mock_mt_monitor_cls.side_effect = _MakeMonitor

    with sync_utils.WithPollingSleepFunction(lambda unused_secs: None):
      self.test.setUp()
      self.test.runTest()
      self.test.tearDown()

    self.assertEqual(
        events,
        [
            'poll:1',
            'set_html',
            'poll:0',
            'reopen',
            'grab',
            'init_ui',
            'start_daemon',
            'close_dispatcher',
            'poll:1',
            'poll:0',
            'ungrab',
        ],
    )
    self.ui.SetHTML.assert_called_once_with(
        _('Please remove all contacts from the touchscreen.'), id='prompt')
    self.mock_ts_monitor_cls.assert_called_once_with(reopened_device,
                                                     self.frontend_proxy)
    self.mock_state.DeviceSetDisplayProperties.assert_has_calls([
        mock.call('internal-0', {
            'rotation': 0
        }),
        mock.call('internal-0', {
            'rotation': -1
        }),
    ])

  def testTouchscreenDetectsBtnTouchWithoutActiveSlot(self):
    device = mock.MagicMock()
    self.mock_find_device.return_value = device

    poll_states = iter([
        _MakeMultiTouchState(num_fingers=0, btn_touch=True),
        _MakeMultiTouchState(num_fingers=0, btn_touch=False),
        _MakeMultiTouchState(num_fingers=0, btn_touch=False),
    ])

    def _MakeMonitor(unused_dev):
      monitor = mock.MagicMock()
      monitor.GetState.return_value = next(poll_states)
      return monitor

    self.mock_mt_monitor_cls.side_effect = _MakeMonitor

    with sync_utils.WithPollingSleepFunction(lambda unused_secs: None):
      self.test.setUp()
      self.test.runTest()
      self.test.tearDown()

    self.assertEqual(self.mock_mt_monitor_cls.call_count, 3)
    device.grab.assert_called_once_with()
    device.ungrab.assert_called_once_with()

  def _RunStylusClearCheck(self, hover_mode, expected_code):
    self.mock_find_device.reset_mock()
    self.mock_st_monitor_cls.reset_mock()
    self.mock_stylus_monitor_cls.reset_mock()
    self.ui.InitJSTestObject.reset_mock()
    self.ui.SetHTML.reset_mock()

    device = mock.MagicMock()
    self.mock_find_device.return_value = device
    self.test.args = _MakeArgs(stylus=True, hover_mode=hover_mode)

    events: List[str] = []
    device.grab.side_effect = lambda: events.append('grab')
    device.ungrab.side_effect = lambda: events.append('ungrab')
    self.ui.InitJSTestObject.side_effect = lambda *args: (events.append(
        'init_ui'), self.frontend_proxy)[1]

    poll_states = iter([
        _MakeSingleTouchState({
            touchscreen.ecodes.BTN_TOUCH: True
        }),
        _MakeSingleTouchState({
            touchscreen.ecodes.BTN_TOOL_PEN: True
        }),
        _MakeSingleTouchState({
            touchscreen.ecodes.BTN_TOOL_RUBBER: True
        }),
        _MakeSingleTouchState({
            touchscreen.ecodes.BTN_TOUCH: False,
            touchscreen.ecodes.BTN_TOOL_PEN: False,
        }),
        _MakeSingleTouchState({
            touchscreen.ecodes.BTN_TOOL_PEN: True
        }),
        _MakeSingleTouchState({
            touchscreen.ecodes.BTN_TOOL_PEN: False
        }),
    ])

    def _MakeMonitor(unused_dev):
      monitor = mock.MagicMock()
      monitor.GetState.return_value = next(poll_states)
      return monitor

    self.mock_st_monitor_cls.side_effect = _MakeMonitor

    with sync_utils.WithPollingSleepFunction(lambda unused_secs: None):
      self.test.setUp()
      self.test.runTest()
      self.test.tearDown()

    self.assertEqual(events, ['grab', 'init_ui', 'ungrab'])
    self.assertEqual(self.mock_st_monitor_cls.call_count, 6)
    self.ui.SetHTML.assert_called_once_with(
        _('Please remove all contacts from the touchscreen.'), id='prompt')
    self.mock_find_device.assert_called_once_with(None,
                                                  evdev_utils.IsStylusDevice)
    self.mock_stylus_monitor_cls.assert_called_once_with(
        device, self.frontend_proxy, expected_code)

  def testStylusWaitsForTouchAndHoverCleared(self):
    for hover_mode, expected_code in (
        (False, touchscreen.ecodes.BTN_TOUCH),
        (True, touchscreen.ecodes.BTN_TOOL_PEN),
    ):
      with self.subTest(hover_mode=hover_mode):
        self._RunStylusClearCheck(hover_mode, expected_code)

  def testTimeoutWaitingForContactsClearedProceedsSafely(self):
    device = mock.MagicMock()
    self.mock_find_device.return_value = device
    self.mock_mt_monitor_cls.return_value.GetState.return_value = (
        _MakeMultiTouchState(num_fingers=1))

    now = [0.0]

    def _AdvanceSleep(secs):
      now[0] += secs

    with mock.patch.object(time_utils, 'MonotonicTime',
                           side_effect=lambda: now[0]):
      with sync_utils.WithPollingSleepFunction(_AdvanceSleep):
        with self.assertLogs(level='WARNING') as logs:
          self.test.setUp()
          self.test.runTest()
          self.test.tearDown()

    device.grab.assert_called_once_with()
    device.ungrab.assert_called_once_with()
    self.ui.SetHTML.assert_called_once_with(
        _('Please remove all contacts from the touchscreen.'), id='prompt')
    self.assertEqual(len(logs.output), 2)
    self.mock_state.DeviceSetDisplayProperties.assert_has_calls([
        mock.call('internal-0', {
            'rotation': 0
        }),
        mock.call('internal-0', {
            'rotation': -1
        }),
    ])

  def testTearDownSkipsUngrabIfRunTestFailsBeforeGrab(self):
    device = mock.MagicMock()
    self.mock_find_device.return_value = device
    self.mock_mt_monitor_cls.return_value.GetState.return_value = (
        _MakeMultiTouchState(num_fingers=0))
    device.grab.side_effect = OSError('busy')

    with sync_utils.WithPollingSleepFunction(lambda unused_secs: None):
      self.test.setUp()
      with self.assertRaises(OSError):
        self.test.runTest()
      poll_count_before_teardown = self.mock_mt_monitor_cls.call_count
      self.test.tearDown()

    device.ungrab.assert_not_called()
    self.ui.SetHTML.assert_not_called()
    self.assertEqual(self.mock_mt_monitor_cls.call_count,
                     poll_count_before_teardown)
    self.mock_state.DeviceSetDisplayProperties.assert_has_calls([
        mock.call('internal-0', {
            'rotation': 0
        }),
        mock.call('internal-0', {
            'rotation': -1
        }),
    ])

  def testTearDownStillUngrabsAndRestoresRotationIfContactCheckFails(self):
    device = mock.MagicMock()
    self.mock_find_device.return_value = device
    idle_monitor = mock.MagicMock()
    idle_monitor.GetState.return_value = _MakeMultiTouchState(num_fingers=0)
    self.mock_mt_monitor_cls.side_effect = [
        idle_monitor,
        OSError('device disconnected'),
    ]

    with sync_utils.WithPollingSleepFunction(lambda unused_secs: None):
      self.test.setUp()
      self.test.runTest()
      with self.assertRaises(OSError):
        self.test.tearDown()

    device.grab.assert_called_once_with()
    device.ungrab.assert_called_once_with()
    self.mock_state.DeviceSetDisplayProperties.assert_has_calls([
        mock.call('internal-0', {
            'rotation': 0
        }),
        mock.call('internal-0', {
            'rotation': -1
        }),
    ])


if __name__ == '__main__':
  unittest.main()

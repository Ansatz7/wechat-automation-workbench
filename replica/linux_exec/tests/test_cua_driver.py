"""只运行冒充命令行，不连接真实 cua-driver 或微信。"""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from linux_exec.cua_driver import CuaDriver, MAX_READ_DEPTH
from linux_exec.driver import (ActionRejected, AmbiguousElement, DriverTimeout,
                               DriverUnavailable, Element, ElementNotFound,
                               FakeClock, Occluded, Rect, Selector, WindowInfo)


BOUNDS = {'x': 100, 'y': 200, 'w': 400, 'h': 300}
WINDOW = WindowInfo(7, '42', '虚构窗口', '虚构应用', Rect(100, 200, 400, 300), True, 2)
CANARY = 'PRIVATE_CANARY_DO_NOT_LEAK'


def row(**overrides):
    return {'role': 'text', 'label': '搜索', 'description': '', 'depth': 4,
            'frame': {'x': 120, 'y': 230, 'w': 80, 'h': 20},
            'enabled': True, 'value': '', 'element_token': 'fresh-token', **overrides}


def state(rows=None, **extra):
    return {'structuredContent': {'window_bounds': BOUNDS,
                                  'elements': [row()] if rows is None else rows, **extra}}


def call(tool, response, **options):
    return {'tool': tool, 'response': response, **options}


class StubAtspi:
    def __init__(self):
        self.calls = []
        self.elements = [Element('text', '搜索', '', 4, Rect(120, 230, 80, 20), True, '')]

    def top_level_role(self, bounds):
        return 'filler'

    def read(self, bounds):
        self.calls.append(('read', bounds))
        return self.elements

    def set_text(self, bounds, selector, text):
        self.calls.append(('set_text', bounds, selector, text))
        return '读回不同值'


class CloseTests(unittest.TestCase):
    def test_close_ends_every_used_session_and_swallows_failures(self):
        driver = CuaDriver(FakeClock(), session_label='first')
        driver.used_labels.append('second')
        with patch('linux_exec.cua_driver.subprocess.run',
                   side_effect=[OSError('x'), None]) as run:
            driver.close()
        sessions = [json.loads(c.args[0][2])['session'] for c in run.call_args_list]
        self.assertEqual(sessions, ['first', 'second'])
        self.assertTrue(all(c.args[0][1] == 'end_session' for c in run.call_args_list))


class CuaDriverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.script = Path(self.tmp.name) / 'script.json'
        self.env = patch.dict(os.environ, {'FAKE_CUA_SCRIPT': str(self.script)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.driver = CuaDriver(FakeClock(), executable=str(
            Path(__file__).with_name('fake_cua_driver.py').resolve()))

    def prepare(self, calls):
        self.script.write_text(json.dumps({'calls': calls}))
        for suffix in ('.cursor', '.calls'):
            self.script.with_suffix(suffix).unlink(missing_ok=True)

    def calls(self):
        return [json.loads(line) for line in self.script.with_suffix('.calls').read_text().splitlines()]

    def assert_private_error(self, kind, operation):
        with self.assertRaises(kind) as caught:
            operation()
        self.assertNotIn(CANARY, str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)

    def test_list_windows(self):
        self.prepare([call('list_windows', {'structuredContent': {'windows': [{
            'pid': 7, 'window_id': 42, 'title': '虚构窗口', 'app_name': '虚构应用',
            'bounds': BOUNDS, 'is_on_screen': True, 'z_index': 2}]}})])
        self.assertEqual(self.driver.list_windows(), [WINDOW])

    def test_filter_discards_foreign_and_unbounded_rows(self):
        self.prepare([call('get_window_state', state([
            row(), row(label=CANARY, frame={'x': 800, 'y': 200, 'w': 80, 'h': 20}),
            row(label=CANARY, frame=None),
            row(label=CANARY, frame={'x': 90, 'y': 200, 'w': 80, 'h': 20}),
            row(label=CANARY, frame={'x': 120, 'y': 100, 'w': 80, 'h': 20})]))])
        elements = self.driver.find_all(WINDOW, Selector())
        self.assertEqual(len(elements), 1)
        self.assertEqual(elements[0].name, '搜索')
        self.assertFalse(hasattr(elements[0], 'element_token'))
        self.assertNotIn(CANARY, repr(vars(self.driver)))

    def test_tree_read_is_depth_limited(self):
        # 读树越深越慢，且 15 层以后读不到新元素（surface 实测 0.26 秒对 0.67 秒）。
        self.prepare([call('get_window_state', state())])
        self.driver.find_all(WINDOW, Selector())
        args = self.calls()[0]['args']
        self.assertEqual(args['max_depth'], MAX_READ_DEPTH)
        self.assertFalse(args['include_screenshot'])

    def test_read_depth_covers_every_selector_in_the_flow(self):
        # 选择器比读取深度更深，就会读不到控件，流程只会报“找不到”。新增更深的选择器时先改这里的常量。
        import re
        package = Path(__file__).resolve().parent.parent
        deepest = 0
        for name in ('moments_flow.py', 'visibility.py', 'retry.py'):
            text = (package / name).read_text(encoding='utf-8')
            for match in re.finditer(r'depth\s*=\s*(?:\((\d+)\s*,\s*(\d+)\)|(\d+))', text):
                deepest = max(deepest, *(int(g) for g in match.groups() if g))
        self.assertGreaterEqual(deepest, 13)  # 正则确实扫到了东西，不是空转
        self.assertGreater(MAX_READ_DEPTH, deepest)

    def test_selectors_and_find_zero(self):
        for selector, count in [(Selector(role='text', name='搜', name_match='prefix',
                                          depth=(3, 5), description=''), 1),
                                (Selector(name='不存在'), 0), (Selector(depth=8), 0),
                                (Selector(description='不同'), 0)]:
            self.prepare([call('get_window_state', state())])
            self.assertEqual(len(self.driver.find_all(WINDOW, selector)), count)
        self.prepare([call('get_window_state', state())])
        self.assertIsNone(self.driver.find(WINDOW, Selector(name='不存在')))

    def test_zero_and_ambiguous_never_act(self):
        for method in ('click', 'set_text', 'find'):
            self.prepare([call('get_window_state', state([row(), row()]))])
            args = (WINDOW, Selector(name='搜索')) + (('输入',) if method == 'set_text' else ())
            with self.assertRaises(AmbiguousElement):
                getattr(self.driver, method)(*args)
            self.assertEqual(len(self.calls()), 1)
        for method in ('click', 'set_text'):
            self.prepare([call('get_window_state', state())])
            args = (WINDOW, Selector(name=CANARY)) + (('输入',) if method == 'set_text' else ())
            self.assert_private_error(ElementNotFound, lambda: getattr(self.driver, method)(*args))
            self.assertEqual(len(self.calls()), 1)

    def test_click_refreshes_and_unverifiable_is_none(self):
        self.prepare([call('get_window_state', state()),
                      call('click', {'effect': 'unverifiable'}, args={
                          'target': {'kind': 'window', 'pid': 7, 'window_id': 42},
                          'element_token': 'fresh-token', 'delivery_mode': 'background'})])
        self.assertIsNone(self.driver.click(WINDOW, Selector(name='搜索')))

    def test_set_text_uses_readback_not_effect_or_echo(self):
        self.prepare([call('get_window_state', state()),
                      call('set_value', {'effect': 'suspected_noop', 'value': '输入'},
                           args={'pid': 7, 'element_token': 'fresh-token', 'value': '输入'}),
                      call('get_window_state', state([row(value='读回值')]))])
        self.assertEqual(self.driver.set_text(WINDOW, Selector(name='搜索'), '输入'), '读回值')

    def test_expired_session_changes_once_and_never_reuses(self):
        old = self.driver.session_label
        self.prepare([call('list_windows', {'isError': True, 'error': 'session has ended'}),
                      call('list_windows', {'windows': []}),
                      call('list_windows', {'isError': True, 'error': 'session has ended'}),
                      call('list_windows', {'windows': []})])
        self.assertEqual(self.driver.list_windows(), [])
        first = self.driver.session_label
        self.assertEqual(self.driver.list_windows(), [])
        second = self.driver.session_label
        self.assertEqual(len({old, first, second}), 3)
        self.assertEqual([c['args']['session'] for c in self.calls()], [old, first, first, second])

    def test_second_expiry_stops(self):
        self.prepare([call('list_windows', {'isError': True, 'error': 'session has ended'})] * 2)
        with self.assertRaises(DriverUnavailable):
            self.driver.list_windows()
        self.assertEqual(len(self.calls()), 2)

    def test_errors_are_classified_and_sanitized(self):
        for code, kind in [('target_occluded', Occluded),
                           ('point_owned_by_another_element', ActionRejected),
                           ('screenshot_context_missing', ActionRejected),
                           ('stale_element_token', ActionRejected),
                           ('timeout', DriverTimeout), ('daemon unavailable', DriverUnavailable)]:
            self.prepare([call('press_key', {'isError': True, 'error': {
                'code': code, 'message': CANARY}})])
            self.assert_private_error(kind, lambda: self.driver.press_key(WINDOW, 'Escape'))

    def test_cli_failures_timeout_invalid_json_missing_executable(self):
        self.prepare([call('list_windows', {}, raw=CANARY, exit_code=1, stderr=CANARY)])
        self.assert_private_error(DriverUnavailable, self.driver.list_windows)
        self.prepare([call('list_windows', {}, raw=CANARY)])
        self.assert_private_error(DriverUnavailable, self.driver.list_windows)
        self.prepare([call('list_windows', {}, sleep=1)])
        self.driver.timeout = 0.05
        self.assert_private_error(DriverTimeout, self.driver.list_windows)
        self.driver.executable = str(Path(self.tmp.name) / 'missing')
        self.assert_private_error(DriverUnavailable, self.driver.list_windows)

    def test_atspi_blind_click_uses_frame_and_screenshot(self):
        stub = StubAtspi()
        self.driver.atspi = stub
        foreign = row(label=CANARY, frame={'x': 800, 'y': 200, 'w': 80, 'h': 20})
        self.prepare([call('get_window_state', state([foreign])),
                      call('get_window_state', state([]), args={'include_screenshot': True}),
                      call('click', {'effect': 'unverifiable'}, args={
                          'pid': 7, 'window_id': 42, 'x': 60, 'y': 40,
                          'delivery_mode': 'background'})])
        self.assertIsNone(self.driver.click(WINDOW, Selector(name='搜索')))
        self.assertEqual(stub.calls, [('read', WINDOW.bounds)])
        self.assertNotIn('element_token', self.calls()[-1]['args'])

    def test_atspi_text_and_read(self):
        stub = StubAtspi()
        self.driver.atspi = stub
        self.prepare([call('get_window_state', state([]))] * 2)
        self.assertEqual(self.driver.find(WINDOW, Selector(name='搜索')), stub.elements[0])
        self.assertEqual(self.driver.set_text(WINDOW, Selector(name='搜索'), '输入'), '读回不同值')
        self.assertEqual(stub.calls[-1], ('set_text', WINDOW.bounds, Selector(name='搜索'), '输入'))

    def test_atspi_unavailable(self):
        self.prepare([call('get_window_state', state([]))])
        self.assert_private_error(DriverUnavailable, lambda: self.driver.find_all(WINDOW, Selector()))
        self.driver.atspi = StubAtspi()
        self.driver.atspi.read = lambda bounds: (_ for _ in ()).throw(RuntimeError(CANARY))
        self.prepare([call('get_window_state', state([]))])
        self.assert_private_error(DriverUnavailable, lambda: self.driver.click(WINDOW, Selector()))

    def test_long_text_retains_controls_far_below_window(self):
        self.prepare([call('get_window_state', state([row(
            frame={'x': 120, 'y': 3286, 'w': 80, 'h': 20})]))])
        self.assertEqual(self.driver.find(WINDOW, Selector(name='搜索')).frame.y, 3286)

    def test_filler_ignores_overlapping_editor_controls(self):
        stub = StubAtspi()
        self.driver.atspi = stub
        self.prepare([call('get_window_state', state([row(label=CANARY)]))])
        self.assertEqual(self.driver.find_all(WINDOW, Selector()), stub.elements)

    def test_frame_and_unknown_role_use_cua_tree(self):
        stub = StubAtspi()
        self.driver.atspi = stub
        for role in ('frame', None, 'unavailable'):
            def top_level_role(bounds):
                if role == 'unavailable':
                    raise DriverUnavailable()
                return role
            stub.top_level_role = top_level_role
            self.prepare([call('get_window_state', state())])
            self.assertEqual(self.driver.find(WINDOW, Selector(name='搜索')).name, '搜索')
            self.assertEqual(stub.calls, [])

    def test_nonzero_action_error_is_not_cli_unavailable(self):
        self.prepare([call('press_key', {'isError': True, 'error': {
            'code': 'point_owned_by_another_element', 'message': CANARY}}, exit_code=1)])
        self.assert_private_error(ActionRejected, lambda: self.driver.press_key(WINDOW, 'Escape'))

    def test_geometry_readback_raise_and_key(self):
        self.prepare([call('set_window_frame', {'effect': 'unverifiable'}, args={
            'pid': 7, 'window_id': 42, 'x': 100, 'y': 200, 'width': 400, 'height': 300}),
            call('list_windows', {'windows': [{'pid': 7, 'window_id': 42,
                 'bounds': {**BOUNDS, 'y': 238}}]}),
            call('bring_to_front', {}, args={'pid': 7, 'window_id': 42}),
            call('press_key', {'effect': 'suspected_noop'}, args={
                'pid': 7, 'window_id': 42, 'key': 'Escape', 'delivery_mode': 'background'})])
        self.assertEqual(self.driver.set_window_frame(WINDOW, 100, 200, 400, 300),
                         Rect(100, 238, 400, 300))
        self.assertIsNone(self.driver.raise_window(WINDOW))
        self.assertIsNone(self.driver.press_key(WINDOW, 'Escape'))


if __name__ == '__main__':
    unittest.main()

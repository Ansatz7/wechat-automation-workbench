"""cua-driver 的同步适配；原始树和句柄只在一次动作内使用，不输出日志。

AT-SPI 替身须提供 top_level_role(bounds)、read(bounds)、set_text(bounds, selector,
text)。非 frame 顶层窗口走补盲区路径；角色未知时仍尝试 cua-driver。
"""

import json
import os
import subprocess
import uuid

from .driver import (ActionRejected, AmbiguousElement, DriverError, DriverTimeout,
                     DriverUnavailable, Element, ElementNotFound, Occluded, Rect,
                     WindowInfo)


# 读控件树时让 cua-driver 最多往下走几层。实测（surface，朋友圈窗口）：耗时随深度涨，
# 14 层 0.26 秒，40 层 0.67 秒；15 层以后读到的元素数不再增加，多出的时间都花在丢掉的装饰层上。
# 必须大于所有选择器用到的最大深度（现为 13，由 test_cua_driver 里的测试守住）。
MAX_READ_DEPTH = 14


def _rect(data):
    try:
        return Rect(int(data['x']), int(data['y']),
                    int(data.get('w', data.get('width'))),
                    int(data.get('h', data.get('height'))))
    except (KeyError, TypeError, ValueError):
        raise DriverUnavailable() from None


def _inside(frame, bounds):
    # 长正文可把本窗口控件撑到下方；不设下边界，排除左侧及上方其他窗口。
    return (frame is not None and frame.w > 0 and frame.h > 0
            and bounds.x <= frame.x and frame.y >= bounds.y - 2
            and frame.x + frame.w <= bounds.x + bounds.w)


def _matches(element, selector):
    depth = selector.depth
    return ((selector.role is None or element.role == selector.role)
            and (selector.name is None or
                 (element.name.startswith(selector.name) if selector.name_match == 'prefix'
                  else element.name == selector.name))
            and (selector.description is None or element.description == selector.description)
            and (depth is None or (element.depth == depth if isinstance(depth, int)
                                  else depth[0] <= element.depth <= depth[1])))


class CuaDriver:
    timeout = 12

    def __init__(self, clock, session_label=None, atspi=None, executable='cua-driver'):
        self.clock = clock
        self.session_label = session_label or self._new_session()
        self.used_labels = [self.session_label]
        self.atspi = atspi
        self.executable = executable

    def close(self):
        """结束本次用过的所有 cua 会话。

        X11 上每个会话第一次后台点击/按键会让守护进程新建一对 XInput 主设备（虚拟指针和键盘），
        会话不结束就一直留着（空闲 30 分钟才回收），多了会让 Chromium 内核软件收不到物理键盘。
        尽力而为：失败不影响发布结果。
        """
        for label in self.used_labels:
            try:
                subprocess.run([self.executable, 'end_session', json.dumps({'session': label})],
                               capture_output=True, text=True, timeout=5)
            except Exception:
                pass

    @staticmethod
    def _new_session():
        return f'moments-exec-{os.getpid()}-{uuid.uuid4().hex}'

    def _call(self, tool, args):
        for attempt in range(2):
            try:
                result = subprocess.run(
                    [self.executable, tool, json.dumps({**args, 'session': self.session_label})],
                    capture_output=True, text=True, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                raise DriverTimeout() from None
            except (OSError, UnicodeError):
                raise DriverUnavailable() from None
            payload = {}
            try:
                payload = json.loads(result.stdout)
                if not isinstance(payload, dict):
                    raise ValueError()
                data = payload.get('structuredContent', payload)
                if not isinstance(data, dict):
                    raise ValueError()
            except (ValueError, TypeError):
                payload = {}
                data = {}
                if not result.returncode:
                    raise DriverUnavailable() from None
            # 只看错误信封，不把元素正文当作错误或日志。
            error = data.get('error') or payload.get('error')
            failed = (result.returncode or payload.get('isError', False)
                      or data.get('isError', False) or error)
            # 实测的错误信封可以只有 code（如 screenshot_context_missing、target_occluded），
            # 没有 success:false；成功的结果一定带 effect/elements/windows/delivery 之一。
            if (isinstance(data.get('code'), str) and data['code']
                    and (data.get('effect') == 'none'
                         or not any(k in data for k in ('effect', 'elements', 'windows', 'delivery')))):
                failed = True
                error = data
            elif data.get('code') and data.get('success') is False:
                failed = True
                error = data
            if failed:
                detail = json.dumps(error or payload, ensure_ascii=False) + result.stderr
                lowered = detail.lower()
                if 'session has ended' in lowered:
                    self.session_label = self._new_session()
                    self.used_labels.append(self.session_label)
                    if attempt == 0:
                        continue
                    raise DriverUnavailable() from None
                if 'target_occluded' in lowered:
                    raise Occluded() from None
                if 'timeout' in lowered or 'timed out' in lowered:
                    raise DriverTimeout() from None
                if any(word in lowered for word in (
                        'point_owned_by_another_element', 'screenshot_context_missing',
                        'stale_element', 'point_outside_window', 'action_rejected',
                        'element_bounds_unavailable')):
                    raise ActionRejected() from None
                if (result.returncode or any(word in lowered for word in
                        ('unavailable', 'daemon', 'connection refused', 'not found'))):
                    raise DriverUnavailable() from None
                raise ActionRejected() from None
            return data
        raise DriverUnavailable()

    @staticmethod
    def _window_args(window):
        try:
            return {'pid': window.pid, 'window_id': int(window.window_id)}
        except (TypeError, ValueError):
            raise DriverUnavailable() from None

    def list_windows(self):
        data = self._call('list_windows', {})
        try:
            return [WindowInfo(int(w['pid']), str(w['window_id']), w.get('title', ''),
                               w.get('app_name', ''), _rect(w['bounds']),
                               bool(w.get('is_on_screen', False)), w.get('z_index'))
                    for w in data['windows']]
        except (KeyError, TypeError, ValueError):
            raise DriverUnavailable() from None

    def _state(self, window, screenshot=False):
        return self._call('get_window_state', {
            **self._window_args(window), 'include_screenshot': screenshot,
            'max_depth': MAX_READ_DEPTH, 'max_elements': 3000})

    def _atspi(self, method, *args):
        if self.atspi is None:
            raise DriverUnavailable()
        try:
            return getattr(self.atspi, method)(*args)
        except DriverError:
            raise
        except Exception:
            raise DriverUnavailable() from None

    def _read(self, window):
        state = self._state(window)
        bounds = _rect(state.get('window_bounds'))
        role = None
        if self.atspi is not None:
            try:
                role = self._atspi('top_level_role', bounds)
            except DriverUnavailable:
                pass
        if role is not None and role != 'frame':
            del state
            elements = self._atspi('read', bounds)
            return bounds, [(e, None) for e in elements if _inside(e.frame, bounds)], True
        rows = []
        for row in state.get('elements', []):
            frame = _rect(row['frame']) if row.get('frame') else None
            if not _inside(frame, bounds):
                continue
            element = Element(row.get('role', ''), row.get('label', ''),
                              row.get('description', ''), row.get('depth', 0), frame,
                              bool(row.get('enabled', True)), row.get('value'))
            rows.append((element, row.get('element_token')))
        # 整棵应用树在这里释放，不留存在实例里。
        del state
        if not rows and self.atspi is None:
            raise DriverUnavailable()
        return bounds, rows, False

    def find_all(self, window, selector):
        _, rows, _ = self._read(window)
        return [e for e, _ in rows if _matches(e, selector)]

    def find(self, window, selector):
        matches = self.find_all(window, selector)
        if len(matches) > 1:
            raise AmbiguousElement(selector=selector, window=window, matches=len(matches))
        return matches[0] if matches else None

    def _unique(self, window, selector):
        bounds, rows, blind = self._read(window)
        matches = [(e, token) for e, token in rows if _matches(e, selector)]
        if not matches:
            raise ElementNotFound(selector=selector, window=window, matches=0)
        if len(matches) != 1:
            raise AmbiguousElement(selector=selector, window=window, matches=len(matches))
        return bounds, *matches[0], blind

    def click(self, window, selector):
        bounds, element, token, blind = self._unique(window, selector)
        if blind:
            state = self._state(window, screenshot=True)
            current = _rect(state.get('window_bounds'))
            if current != bounds:
                raise ActionRejected()
            frame = element.frame
            args = {**self._window_args(window),
                    'x': frame.x + frame.w // 2 - bounds.x,
                    'y': frame.y + frame.h // 2 - bounds.y}
        else:
            if not token:
                raise ActionRejected()
            args = {'target': {'kind': 'window', **self._window_args(window)},
                    'element_token': token}
        self._call('click', {**args, 'delivery_mode': 'background'})
        # confirmed/unverifiable 均不代表流程成功。
        return None

    def set_text(self, window, selector, text):
        bounds, _, token, blind = self._unique(window, selector)
        if blind:
            value = self._atspi('set_text', bounds, selector, text)
        else:
            if not token:
                raise ActionRejected()
            self._call('set_value', {'pid': window.pid, 'element_token': token,
                                     'value': text})
            _, element, _, _ = self._unique(window, selector)
            value = element.value
        if not isinstance(value, str):
            raise DriverUnavailable()
        return value

    def set_window_frame(self, window, x, y, w, h):
        self._call('set_window_frame', {**self._window_args(window),
                                      'x': x, 'y': y, 'width': w, 'height': h})
        for current in self.list_windows():
            if current.pid == window.pid and current.window_id == window.window_id:
                return current.bounds
        raise DriverUnavailable()

    def raise_window(self, window):
        self._call('bring_to_front', self._window_args(window))

    def scroll(self, window, selector, direction='down', amount=3):
        bounds, element, _, _ = self._unique(window, selector)
        frame = element.frame
        if frame is None or direction not in ('down', 'up') or amount < 1:
            raise ActionRejected()
        # 坐标滚动需要带截图的快照；在控件中心滚动，不声称成功。
        self._state(window, screenshot=True)
        self._call('scroll', {**self._window_args(window), 'direction': direction,
                              'amount': int(amount), 'by': 'line',
                              'x': frame.x + frame.w // 2 - bounds.x,
                              'y': frame.y + frame.h // 2 - bounds.y,
                              'delivery_mode': 'background'})
        return None

    def press_key(self, window, key):
        self._call('press_key', {**self._window_args(window), 'key': key,
                                 'delivery_mode': 'background'})

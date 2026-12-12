#!/usr/bin/env python3
"""Verify live-test retries do not weaken status assertions or replay unknown outcomes."""
import importlib.util
import pathlib
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location('native_live', pathlib.Path(__file__).with_name('test-native-domains-live.py'))
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)


def response(code, status):
    return code, {'status': status}, ''


class BusyRetry(unittest.TestCase):
    def setUp(self):
        self.sleep = patch.object(live.time, 'sleep').start()
        self.addCleanup(patch.stopall)

    def run_request(self, values, expected=403, path='/account/domains', method='POST', attempts=3):
        request = Mock(side_effect=values)
        result = live.request_with_busy_retry(request, method, path, expected, attempts=attempts)
        return result, request.call_count

    def test_peer_denial_after_recovery_contention(self):
        busy = response(429, 'hosting_busy')
        denied = response(403, 'forbidden')
        self.assertEqual(self.run_request([busy, busy, denied]), (denied, 3))
        self.assertEqual(self.sleep.call_count, 2)

    def test_lifecycle_and_file_worker_busy(self):
        for path, busy, expected in (
            ('/admin/hosting/lifecycle', 'hosting_busy', 202),
            ('/admin/hosting/domains', 'hosting_busy', 200),
            ('/admin/hosting/assign', 'hosting_busy', 409),
            ('/account/home-files/op', 'file_busy', 200),
        ):
            with self.subTest(path=path):
                done = response(expected, 'ok')
                self.assertEqual(self.run_request([response(429, busy), done], expected, path), (done, 2))

    def test_persistent_busy_is_not_success(self):
        busy = response(429, 'hosting_busy')
        self.assertEqual(self.run_request([busy]*3), (busy, 3))

    def test_wrong_success_is_not_retried_or_rewritten(self):
        accepted = response(200, 'ok')
        self.assertEqual(self.run_request([response(429, 'hosting_busy'), accepted]), (accepted, 2))

    def test_other_errors_never_retried(self):
        for code, status in ((429, 'rate_limited'), (409, 'root_recovery_pending'), (503, 'hosting_result_unknown'), (401, 'unauthorized'), (403, 'forbidden')):
            with self.subTest(code=code, status=status):
                result = response(code, status)
                self.assertEqual(self.run_request([result]), (result, 1))
        self.sleep.assert_not_called()

    def test_unlisted_paths_and_methods_never_retried(self):
        busy = response(429, 'hosting_busy')
        for method, path in (('POST', '/auth/login'), ('GET', '/account/domains'), ('POST', '/account/home-files/op')):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.run_request([busy], path=path, method=method), (busy, 1))
        self.sleep.assert_not_called()

    def test_transport_failure_is_not_retried(self):
        req = Mock(side_effect=ConnectionError('unknown outcome'))
        with self.assertRaises(ConnectionError):
            live.request_with_busy_retry(req, 'POST', '/account/domains', 200)
        req.assert_called_once()
        self.sleep.assert_not_called()

    def test_deadline_is_enforced(self):
        busy = response(429, 'hosting_busy')
        req = Mock(return_value=busy)
        with patch.object(live.time, 'monotonic', side_effect=[100, 131]):
            self.assertEqual(live.request_with_busy_retry(req, 'POST', '/account/domains', 403), busy)
        req.assert_called_once()
        self.sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()

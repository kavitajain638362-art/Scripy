import threading
import unittest
from unittest.mock import Mock,patch
from tools import dev


class Launcher(unittest.TestCase):
    def test_reopening_reuses_ready_service(self):
        with patch.object(dev,'status',return_value='ready'),patch.object(dev.subprocess,'Popen') as spawn,patch.object(dev.webbrowser,'open') as open_page:
            self.assertEqual(dev.main(['--open']),0)
            spawn.assert_not_called()
            open_page.assert_called_once_with('http://127.0.0.1:8000')

    def test_existing_other_service_is_not_killed(self):
        with patch.object(dev,'status',return_value='other'),patch.object(dev.subprocess,'Popen') as spawn:
            self.assertEqual(dev.main([]),1)
            spawn.assert_not_called()

    def test_waits_for_worker_readiness(self):
        child=Mock();child.poll.return_value=None
        with patch.object(dev,'status',return_value='ready'):
            dev.wait_ready('http://127.0.0.1:8000',[child],threading.Event())

    def test_failed_child_stops_startup(self):
        child=Mock();child.poll.return_value=1
        with self.assertRaisesRegex(RuntimeError,'service exited'):
            dev.wait_ready('http://127.0.0.1:8000',[child],threading.Event())

    def test_startup_timeout_is_actionable(self):
        with self.assertRaisesRegex(RuntimeError,'did not become ready'):
            dev.wait_ready('http://127.0.0.1:8000',[],threading.Event(),timeout=0)

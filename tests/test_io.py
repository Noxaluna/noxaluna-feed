import contextlib
import io
import json
import os
import socket
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch, Mock, MagicMock
import noxaluna_io as net
from noxaluna_runtime import Run


class Offline(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.dict(os.environ, {"DISCORD_BOT_TOKEN":"dummy-private",
                            "DRY_RUN":"false","INIT_HISTORY":"true"},clear=True))
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError))
        self.sleep = self.enterContext(patch("time.sleep"))
        self.post = self.enterContext(patch.object(net, "post", side_effect=self.ok))
        self.runlog = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def ok(self,url,token,payload):
        return 200, {}, {"channel_id":url.split("/")[-2],"id":str(self.post.call_count)}

    def tearDown(self):
        self.assertNotIn("dummy-private",self.runlog.getvalue())


class IO(Offline):
    def setUp(self):
        super().setUp()
        self.d = net.Delivery(Run(),"steam","test")
        self.ack = Mock()

    def send(self):
        return self.d.send("7","key",{"content":"", "embeds":[{"title":"test"}]},self.ack)

    def test_limit(self):
        self.post.side_effect = [(429,{},{"retry_after":3}), (200,{},{"id":"9","channel_id":"7"})]
        self.assertTrue(self.send())
        self.sleep.assert_called_once_with(3)
        self.ack.assert_called_once_with("9")

    def test_no_blind_retry(self):
        self.post.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.send()
        self.d = net.Delivery(Run(),"steam","test")
        self.assertFalse(self.send())
        self.post.assert_called_once()
        self.ack.assert_not_called()

    def test_bad_ack(self):
        self.post.side_effect = [(200,{},{"id":"9","channel_id":"8"})]
        self.assertFalse(self.send())
        self.assertIn("7",self.d.pending)

    def test_server_error(self):
        self.post.side_effect = [(503,{}, {})]
        self.assertFalse(self.send())
        self.assertIn("7",self.d.pending)
        self.post.assert_called_once()

    def test_write_failure(self):
        net.save("a", [1])
        with patch("os.replace",side_effect=OSError()), self.assertRaises(OSError):
            net.save("a",[2])
        self.assertEqual(net.load("a", list),[1])

    def test_failure_before_post(self):
        with patch.object(net,"save",side_effect=OSError()), self.assertRaises(OSError):
            self.send()
        self.post.assert_not_called()

    def test_retry_read(self):
        response = MagicMock()
        response.__enter__.return_value.status = 200
        response.__enter__.return_value.read.return_value = b'ok'
        limit = urllib.error.HTTPError("x",429,"",{"Retry-After":"4"},None)
        with patch("urllib.request.urlopen",side_effect=[TimeoutError(),limit,response]):
            self.assertEqual(net.read("https://example.invalid",{}), b'ok')
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list],[2,4])

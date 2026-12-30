"""Pruebas de guardado en clones temporales y remoto exclusivamente local."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SAVE = Path(__file__).resolve().parents[1] / ".github" / "guardar.sh"


class GitTests(unittest.TestCase):
    def command(self, *args, check=True):
        return subprocess.run(args, cwd=self.root, env=self.env, capture_output=True,
                              text=True, check=check)

    def git(self, *args):
        return self.command("git", *args).stdout.strip()

    def save(self, name="publicador", check=True):
        return self.command("bash", str(SAVE), name, check=check)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.root), GIT_CONFIG_NOSYSTEM="1",
                        GIT_ALLOW_PROTOCOL="file")
        self.git("init", "-q", "-b", "main")
        self.git("init", "--bare", "-b", "main", "remote.git")
        self.git("remote", "add", "origin", str(self.root / "remote.git"))
        self.git("-c", "user.name=test", "-c", "user.email=test@example.invalid",
                 "commit", "--allow-empty", "-qm", "base")
        self.git("push", "-u", "origin", "main")
        (self.root / "publicador").mkdir()
        self.history = self.root / "publicador/historial.json"

    def test_seed_noop_and_no_rotation(self):
        self.history.write_text("{}")
        self.save()
        head = self.git("rev-parse", "HEAD")
        self.save()
        self.assertEqual(head, self.git("rev-parse", "HEAD"))
        self.history.write_text('{"feed":[]}')
        (self.history.parent / "log_envios.json").write_text("[]")
        self.save()
        self.assertEqual(self.git("--git-dir=remote.git","show","main:publicador/historial.json"),
                         self.history.read_text())

    def test_failed_add(self):
        (self.root / ".gitignore").write_text("historial.json\n")
        self.history.write_text("{}")
        self.assertNotEqual(self.save(check=False).returncode, 0)

    def test_rebase(self):
        self.git("clone", "remote.git", "other")
        (self.root / "other/news").write_text("news")
        self.git("-C","other","add","news")
        self.git("-C","other","-c","user.name=test","-c","user.email=test@example.invalid",
                 "commit","-qm","news")
        self.git("-C","other","push")
        self.history.write_text("{}")
        self.save()
        self.assertTrue((self.root / "news").exists())
        self.assertEqual(self.git("rev-parse","HEAD"), self.git("--git-dir=remote.git","rev-parse","main"))

    def test_failed_push(self):
        self.history.write_text("{}")
        self.git("remote", "set-url", "--push", "origin", str(self.root / "absent"))
        self.assertNotEqual(self.save(check=False).returncode, 0)

    def test_other_components(self):
        for name, files in [("steam", ["historial.json"]), ("feed", ["feed_901.xml","history_901.json"])]:
            (self.root / name).mkdir()
            for file in files:
                (self.root / name / file).write_text("test")
            self.save(name)
            for file in files:
                self.assertEqual(self.git("--git-dir=remote.git","show",f"main:{name}/{file}"),"test")

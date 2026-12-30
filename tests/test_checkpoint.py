import shutil
import subprocess
import noxaluna_io
from test_io import Offline, net, patch, Path, json, os
from noxaluna_runtime import Run

ROOT = Path(__file__).resolve().parents[1]


class Durable(Offline):
    def test_remote(self):
        target = "steam" if (ROOT/"steam").exists() else "publicador"
        os.environ.update(NOX_GIT="true", GIT_ALLOW_PROTOCOL="file",
                          HOME=str(Path.cwd()), GIT_CONFIG_NOSYSTEM="1", PATH=os.defpath)
        def git(*args):
            return subprocess.check_output(["git",*args],text=True,stderr=subprocess.PIPE)
        git("init","--bare","-b","main","remote.git")
        git("init","-b","main")
        git("remote","add","origin",str(Path("remote.git").absolute()))
        git("-c","user.name=test","-c","user.email=t@example.invalid","commit","--allow-empty","-qm","base")
        git("push","origin","main")
        Path(".github").mkdir()
        shutil.copy(ROOT/".github/guardar.sh",".github")
        Path(target).mkdir()
        base = Path.cwd()
        self.enterContext(patch.object(noxaluna_io,"__file__",str(base/"noxaluna_io.py")))
        def remote(name):
            return json.loads(git("--git-dir=../remote.git","show",f"main:{target}/{name}.json"))
        def check(*args):
            self.assertEqual(remote("pendientes_discord")["7"]["clave"],"a")
            return self.ok(*args)
        self.post.side_effect=check
        import contextlib
        with contextlib.chdir(target):
            d=net.Delivery(Run(),target,"dummy-private")
            payload={"content":"","embeds":[{"title":"T"}]}
            self.assertTrue(d.send("7","a",payload,lambda _:net.save("historial.json",["a"])))
            self.assertEqual(remote("pendientes_discord"),{})
            self.assertEqual(remote("historial"),["a"])
            self.post.side_effect=TimeoutError()
            with self.assertRaises(TimeoutError):
                d.send("7","b",payload,self.fail)
            self.assertEqual(remote("pendientes_discord")["7"]["clave"],"b")

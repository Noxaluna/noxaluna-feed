"""Sin red, credenciales reales ni dependencias de terceros."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch.dict(sys.modules, {"requests": Mock(), "feedparser": Mock(), "bs4": Mock()}):
    from steam import noxaluna_bot as steam
    from publicador import bot as pub
    from feed import generate_rss as rss

CFG = dict(nombre="reservado", rss_url="https://example.invalid/rss", channel_id="1",
           mencion="rol", autor="Juego Hispano", imagenes=["https://example.invalid/1.jpg"])
ITEM = dict(id=42, name="Demo", discount_percent=60, original_price=100, final_price=40,
            header_image="https://example.invalid/1.jpg")
ENTRY = dict(title="Prueba", link="https://example.invalid/review", summary="Texto")


class BotTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.dict(os.environ, dict(DISCORD_BOT_TOKEN="reservado",
            FEEDS_JSON=json.dumps([CFG]), CURATOR_IDS="901,902", DRY_RUN="false"), clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.enterContext(patch("time.sleep"))
        self.post = self.enterContext(patch.object(pub.requests, "post", return_value=Obj(status_code=200)))
        self.parse = self.enterContext(patch.object(pub.feedparser, "parse", return_value=Obj(entries=[ENTRY])))
        self.enterContext(patch.object(pub, "buscar_imagen_en_steam", return_value=None))
        self.enterContext(patch.object(pub, "buscar_og_image_en_url", return_value=None))
        self.enterContext(patch.object(pub, "url_imagen_accesible", return_value=True))
        self.url = self.enterContext(patch("urllib.request.urlopen"))
        self.url.return_value.__enter__.return_value.status = 200
        for name, value in dict(ofertas=[ITEM], gratis=[], eventos=[], estado_steam={}, detalles={}).items():
            self.enterContext(patch.object(steam, name, return_value=value))
        self.fetch = self.enterContext(patch.object(rss, "fetch_curator_html", return_value="html"))
        self.enterContext(patch.object(rss, "parse_recommendations", return_value=[]))

    def execute(self, mod, code=0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = mod.main()
        log = output.getvalue()
        self.assertEqual(result, code, log)
        for forbidden in ("reservado", "901,902", "example.invalid"):
            self.assertNotIn(forbidden, log)
        for field in ("resumen", "duracion_ms=", "intento=", "operacion=", "http="):
            self.assertIn(field, log)
        return log

    def test_required(self):
        for mod, key in ((steam,"DISCORD_BOT_TOKEN"), (pub,"DISCORD_BOT_TOKEN"),
                         (pub,"FEEDS_JSON"), (rss,"CURATOR_IDS")):
            with patch.dict(os.environ, {key:" "}):
                self.assertIn(key, self.execute(mod, 1))
        self.post.assert_not_called()
        self.url.assert_not_called()

    def test_invalid_mode(self):
        os.environ["DRY_RUN"] = "typo"
        self.execute(steam, 1)
        self.url.assert_not_called()

    def test_dry(self):
        os.environ.update(DRY_RUN="true", SEMILLA_SIN_ENVIAR="true")
        for file, value in {"history_901.json":"{}", "feed_901.xml":"old",
                            "log_envios.json":"[]", "rotacion_imagenes.json":"{}",
                            "historial.json":"[]"}.items():
            Path(file).write_text(value)
        def snapshot():
            return {f:(f.stat().st_mtime_ns, f.read_bytes()) for f in Path(".").rglob("*") if f.is_file()}
        before = snapshot()
        for mod, count in [(steam,1),(pub,1),(rss,2)]:
            self.assertIn(f"simulados={count}", self.execute(mod))
        os.environ.pop("DISCORD_BOT_TOKEN")
        os.environ["SEMILLA_SIN_ENVIAR"] = "false"
        self.execute(pub)
        self.execute(steam)
        self.assertEqual(before, snapshot())
        self.url.assert_not_called()
        self.post.assert_not_called()

    def test_corrupt(self):
        for mod in (steam, pub):
            for data in ("[", "", '{"bad":1}', '[{}]'):
                Path("historial.json").write_text(data)
                self.execute(mod, 1)
                self.assertEqual(Path("historial.json").read_text(), data)
        self.url.assert_not_called()
        self.post.assert_not_called()

    def test_steam(self):
        steam.eventos.side_effect = TimeoutError("reservado")
        self.assertIn("TimeoutError", self.execute(steam, 20))
        body = json.loads(self.url.call_args.args[0].data)
        self.assertEqual(body["content"], steam.mencion("ofertas")["content"])
        e = body["embeds"][0]
        self.assertEqual(e["author"]["name"], "Juego Hispano · Ofertas")
        self.assertEqual(e["description"], "**-60% (Juego)**")
        self.assertEqual(e["color"], 0x7B2CBF)
        self.execute(steam, 20)
        self.url.assert_called_once()

    def test_feed(self):
        Path("history_901.json").write_text("[")
        self.execute(rss, 20)
        self.assertFalse(Path("feed_901.xml").exists())
        self.assertTrue(Path("feed_902.xml").exists())

    def test_publicador(self):
        os.environ["FEEDS_JSON"] = json.dumps([dict(CFG,nombre="otro"), CFG])
        self.parse.side_effect = [TimeoutError("reservado"), Obj(entries=[ENTRY])]
        self.execute(pub, 20)
        self.post.assert_called_once()
        body = self.post.call_args.kwargs["json"]
        self.assertEqual(body["content"], "rol")
        e = body["embeds"][0]
        self.assertEqual(e["author"], {"name":"Juego Hispano"})
        self.assertEqual(e["title"], "Prueba")
        self.assertEqual(e["description"], "Texto")
        self.assertEqual(e["image"]["url"], CFG["imagenes"][0])

    def test_rejection(self):
        self.post.return_value = Obj(status_code=429, text="reservado")
        self.assertIn("http=429", self.execute(pub, 20))
        self.assertFalse(Path("historial.json").exists())

    def test_seed(self):
        os.environ["SEMILLA_SIN_ENVIAR"] = "true"
        self.execute(pub)
        self.post.assert_not_called()
        self.assertTrue(Path("historial.json").exists())
        self.assertFalse(Path("log_envios.json").exists())

    def test_xml_failure_blocks_commit(self):
        with patch.object(rss, "build_rss_xml", side_effect=[ValueError("reservado"), "ok"]):
            self.execute(rss, 1)
        self.assertTrue(Path("feed_902.xml").exists())

    def test_event_image_fallback(self):
        self.url.side_effect = [TimeoutError(), Obj(read=lambda: b'<meta property="og:image" content="ok">')]
        self.assertEqual(steam.imagen_evento({"title":"winter"}), "ok")

    def test_steam_dry_all(self):
        Path("historial.json").write_text('[{"clave":"estado:ok"}]')
        os.environ["DRY_RUN"] = "true"
        steam.estado_steam.return_value = {"Tienda": False}
        steam.gratis.return_value = [dict(ITEM, discount_percent=100)]
        steam.eventos.return_value = [dict(title="Fest", gid="x", url="https://example.invalid")]
        self.assertIn("simulados=4", self.execute(steam))
        self.url.assert_not_called()

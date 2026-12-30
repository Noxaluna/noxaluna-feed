from test_io import Offline, net, patch, Path, json, os
from feed import generate_rss as rss
from publicador import bot as pub

CFG = dict(nombre="uno",rss_url="https://example.invalid/rss", channel_id="1",
           mencion="rol", autor="Juego Hispano", imagenes=["https://example.invalid/i.jpg"])


def xml(numbers):
    items = "".join(f"<item><title>Juego {n}</title><link>https://example.invalid/{n}</link><description>Texto</description></item>" for n in numbers)
    return f'<rss version="2.0"><channel><title>F</title>{items}</channel></rss>'.encode()


class Feed(Offline):
    def setUp(self):
        super().setUp()
        os.environ.update(FEEDS_JSON=json.dumps([CFG]),CURATOR_IDS="901")
        self.body = xml([1])
        self.enterContext(patch.object(net,"read",side_effect=lambda *a,decode,**kw: decode(self.body)))
        for fn,v in [("url_imagen_accesible",True),("buscar_imagen_en_steam",None),("buscar_og_image_en_url",None)]:
            self.enterContext(patch.object(pub,fn,return_value=v))
        self.fetch = self.enterContext(patch.object(rss,"fetch_curator_html",return_value=
            '<div><a href="https://store.steampowered.com/app/42/demo/">Demo</a> Recomendado "Una gran experiencia de prueba"</div>'))

    def contents(self):
        return [c.args[2]["content"] for c in self.post.call_args_list]

    def test_dry(self):
        os.environ.update(DRY_RUN="true",SEMILLA_SIN_ENVIAR="true")
        self.assertEqual(pub.main(),0)
        self.assertEqual(rss.main(),0)
        self.assertFalse(list(Path().iterdir()))
        self.post.assert_not_called()

    def test_snapshot(self):
        self.assertEqual(pub.main(),0)
        self.assertEqual(self.contents(),["rol"])
        e = self.post.call_args.args[2]["embeds"][0]
        self.assertEqual((e["title"],e["author"]["name"],e["description"]),("Juego 1","Juego Hispano","Texto Texto"))

    def test_queue(self):
        self.body=xml(range(12,0,-1))
        self.assertEqual(pub.main(),0)
        self.assertEqual(self.contents(),["rol"]+[""]*4)
        self.body=xml([12])
        for _ in range(3):
            self.assertEqual(pub.main(),0)
        self.assertEqual(self.contents(),(["rol"]+[""]*4)*2+["rol",""])
        self.assertEqual([c.args[2]["embeds"][0]["title"] for c in self.post.call_args_list],
                         [f"Juego {i}" for i in range(1,13)])

    def test_two_feeds(self):
        self.body=xml(range(10))
        os.environ["FEEDS_JSON"]=json.dumps([CFG,dict(CFG,nombre="dos",channel_id="2")])
        self.assertEqual(pub.main(),0)
        self.assertEqual(self.contents(),(["rol"]+[""]*4)*2)

    def test_first_rejected(self):
        self.body=xml([3,2,1])
        self.post.side_effect=lambda *a:(400,{},{}) if self.post.call_count==1 else self.ok(*a)
        self.assertEqual(pub.main(),20)
        self.assertEqual(self.contents(),["rol","rol",""])

    def test_timeout(self):
        self.body=xml([3,2,1])
        self.post.side_effect=lambda *a: self.ok(*a) if self.post.call_count==1 else (_ for _ in ()).throw(TimeoutError())
        self.assertEqual(pub.main(),20)
        self.assertEqual(pub.main(),20)
        self.assertEqual(self.post.call_count,2)
        self.assertEqual(len(net.load("historial.json",dict)["uno"]),1)

    def test_corrupt(self):
        Path("historial.json").write_text("[")
        self.assertEqual(pub.main(),1)
        self.post.assert_not_called()

    def test_seed(self):
        os.environ["SEMILLA_SIN_ENVIAR"]="true"
        self.body=xml(range(8))
        self.assertEqual(pub.main(),0)
        self.assertEqual(len(net.load("historial.json",dict)["uno"]),8)
        self.post.assert_not_called()

    def test_bad_xml(self):
        self.body=b"<rss><item>"
        self.assertEqual(pub.main(),20)
        self.post.assert_not_called()

    def test_bad_feed(self):
        os.environ["FEEDS_JSON"]=json.dumps([dict(CFG,nombre="bad"),CFG])
        with patch.object(pub,"leer_rss",side_effect=[TimeoutError(),pub.leer_rss(CFG["rss_url"])]):
            self.assertEqual(pub.main(),20)
        self.post.assert_called_once()

    def test_curator(self):
        self.assertEqual(rss.main(),0)
        old=Path("feed_901.xml").read_bytes()
        self.assertIn(b"steam-curator-901-",old)
        self.assertEqual(rss.main(),0)
        self.assertEqual(Path("feed_901.xml").read_bytes(),old)
        os.environ["CURATOR_IDS"]="901,902"
        self.fetch.side_effect=["<div>oops</div>",self.fetch.return_value]
        self.assertEqual(rss.main(),20)
        self.assertEqual(Path("feed_901.xml").read_bytes(),old)
        self.assertTrue(Path("feed_902.xml").exists())

    def test_rollback(self):
        self.assertEqual(rss.main(),0)
        old=Path("feed_901.xml").read_bytes()
        self.fetch.return_value=self.fetch.return_value.replace("gran","nueva")
        with patch.object(net,"save",side_effect=OSError()):
            self.assertEqual(rss.main(),1)
        self.assertEqual(Path("feed_901.xml").read_bytes(),old)

    def test_deny_isolated(self):
        os.environ["FEEDS_JSON"]=json.dumps([CFG,dict(CFG,nombre="dos",channel_id="2")])
        self.post.side_effect=lambda *a:(403,{}, {}) if self.post.call_count==1 else self.ok(*a)
        self.assertEqual(pub.main(),20)
        self.assertEqual(self.post.call_count,2)
        self.assertTrue(net.load("historial.json",dict)["dos"])
        self.assertTrue(net.load("cola_rss.json",dict)["uno"])

    def test_dry_with_data(self):
        net.save("historial.json",{"uno":["old"]})
        net.save("rotacion_imagenes.json",{"uno":2})
        net.save("log_envios.json",[])
        os.environ["DRY_RUN"]="true"
        before={p:p.stat().st_mtime_ns for p in Path().iterdir()}
        self.assertEqual(pub.main(),0)
        self.assertEqual(before,{p:p.stat().st_mtime_ns for p in Path().iterdir()})
        self.post.assert_not_called()

    def test_bad_config(self):
        os.environ.pop("FEEDS_JSON")
        self.assertEqual(pub.main(),1)
        os.environ.pop("CURATOR_IDS")
        self.assertEqual(rss.main(),1)

    def test_unexpected_drop(self):
        Path("feed_901.xml").write_text("<rss><channel><item/><item/><item/></channel></rss>")
        net.save("history_901.json",{})
        self.assertEqual(rss.main(),1)
        self.assertIn("<item/><item/><item/>",Path("feed_901.xml").read_text())

    def test_end_to_end(self):
        self.assertEqual(rss.main(),0)
        self.body = Path("feed_901.xml").read_bytes()
        self.assertEqual(pub.main(),0)
        self.assertEqual(pub.main(),0)
        self.post.assert_called_once()
        self.assertEqual(net.load("historial.json",dict)["uno"],["steam_app:42"])

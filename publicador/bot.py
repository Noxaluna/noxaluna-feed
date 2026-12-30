from datetime import datetime, timezone
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import noxaluna_io as nio
from noxaluna_runtime import HistorialInvalido, monitored, required, warning

import json
import os
import random
import re
import time
import unicodedata
import urllib.parse
import io
import feedparser
import requests

HISTORIAL_FILE = "historial.json"
LOG_FILE = "log_envios.json"
LOGS_DIR = "logs"
ROTACION_FILE = "rotacion_imagenes.json"
IMAGEN_ULTIMO_RECURSO = "https://i.imgur.com/bBgeQQs.jpeg"

DOMINIOS_RESENA_PERMITIDOS = (
    "juegohispano.com",
    "youtube.com",
    "youtu.be",
    "m.youtube.com",
    "steamcommunity.com/id/",
    "steamcommunity.com/profiles/",
)

DOMINIOS_RESENA_BLOQUEADOS = (
    "clickup.com",
    "store.steampowered.com/app/",
)

HEADERS_WEB = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}


def cargar_lista_json(ruta):
    data = nio.load(ruta, list)
    if not all(isinstance(x, dict) for x in data):
        raise HistorialInvalido()
    return data


def cargar_historial_agrupado(ruta):
    if not os.path.exists(ruta):
        return {}
    with open(ruta, "r", encoding="utf-8") as f:
        datos = json.load(f)
    if isinstance(datos, list):
        datos = {"Historial previo": datos} if datos else {}
    if not isinstance(datos, dict):
        raise HistorialInvalido()
    for values in datos.values():
        if not isinstance(values, list) or any(
            type(x) not in (str, int) or not str(x).strip() for x in values
        ):
            raise HistorialInvalido()
    return {k: [str(x) for x in v] for k, v in datos.items()}


def slug_feed(nombre_feed):
    texto = str(nombre_feed or "feed-sin-nombre").strip().lower()
    normalizado = unicodedata.normalize("NFKD", texto)
    sin_acentos = "".join(c for c in normalizado if not unicodedata.combining(c))
    limpio = re.sub(r"[^a-z0-9]+", "-", sin_acentos).strip("-")
    return limpio or "feed-sin-nombre"


def ruta_log_feed(nombre_feed):
    return os.path.join(LOGS_DIR, f"{slug_feed(nombre_feed)}.json")


def normalizar_url_limpia(url):
    u = (url or "").strip()
    if not u:
        return ""
    u = u.split("#", 1)[0].split("?", 1)[0].rstrip("/").lower()
    return u


def extraer_appid_steam(texto):
    match = re.search(
        r"store\.steampowered\.com/app/(\d+)", texto or "", flags=re.IGNORECASE
    )
    if match:
        return match.group(1)
    match_uid = re.search(
        r"store-steampowered-com-app-(\d+)", texto or "", flags=re.IGNORECASE
    )
    if match_uid:
        return match_uid.group(1)
    return ""


def obtener_clave_principal(entry, bloque_raw=""):
    uid = (entry.get("id") or entry.get("link") or "").strip()
    link = (entry.get("link") or "").strip()
    appid = extraer_appid_steam(f"{uid} {link} {bloque_raw}")

    if appid:
        return f"steam_app:{appid}"

    url_limpia = normalizar_url_limpia(link)
    return url_limpia or uid


def obtener_claves_equivalentes(entry, bloque_raw=""):
    uid = (entry.get("id") or entry.get("link") or "").strip()
    link = (entry.get("link") or "").strip()
    url_limpia = normalizar_url_limpia(link)
    appid = extraer_appid_steam(f"{uid} {link} {bloque_raw}")

    claves = []
    if appid:
        claves.append(f"steam_app:{appid}")
    if url_limpia and url_limpia not in claves:
        claves.append(url_limpia)
    if uid and uid not in claves:
        claves.append(uid)
    return claves


def construir_set_feed(lista_feed, historial_previo=None):
    vistos = set()
    fuentes = list(lista_feed or []) + list(historial_previo or [])
    for item in fuentes:
        s = str(item or "").strip()
        if not s:
            continue
        if "::" in s:
            s = s.split("::", 1)[1]
        vistos.add(s)
        url_limpia = normalizar_url_limpia(s)
        if url_limpia:
            vistos.add(url_limpia)
        appid = extraer_appid_steam(s)
        if appid:
            vistos.add(f"steam_app:{appid}")
    return vistos


def ya_registrado(claves_entrada, historial_set):
    return any(c in historial_set for c in claves_entrada)


def parsear_color(valor_color, defecto=7225568):
    if isinstance(valor_color, int):
        return valor_color
    if isinstance(valor_color, str):
        limpio = valor_color.strip().lstrip("#")
        if re.fullmatch(r"[0-9a-fA-F]{6}", limpio):
            return int(limpio, 16)
        if limpio.isdigit():
            return int(limpio)
    return defecto


def desempaquetar_url_steam(url):
    u = (url or "").strip()
    if not u:
        return ""
    match_lf = re.search(
        r"https?://steamcommunity\.com/linkfilter/\?(?:url=|u=)([^&\s\"'<>)]+)",
        u,
        flags=re.IGNORECASE,
    )
    if match_lf:
        decodificada = urllib.parse.unquote(match_lf.group(1)).strip()
        if decodificada.startswith(("http://", "https://")):
            return decodificada
    return u


def extraer_enlace_juego(entry, texto_html):
    enlace = desempaquetar_url_steam((entry.get("link") or "").strip())
    if "store.steampowered.com/app/" in enlace:
        return enlace

    match_app = re.search(
        r"https?://store\.steampowered\.com/(?:app|curator)/[^\s\"'<>]+",
        texto_html or "",
    )
    if match_app:
        return desempaquetar_url_steam(match_app.group(0))

    return enlace


def _es_url_resena_valida(url):
    u = desempaquetar_url_steam((url or "").strip())
    if not u.startswith(("http://", "https://")):
        return False
    low = u.lower()
    if any(b in low for b in DOMINIOS_RESENA_BLOQUEADOS):
        return False
    parts = urllib.parse.urlsplit(u)
    host = parts.hostname or ""
    for rule in DOMINIOS_RESENA_PERMITIDOS:
        domain, _, path = rule.partition("/")
        if (host == domain or host.endswith("." + domain)) and parts.path.startswith("/" + path):
            return True
    return False


def extraer_enlace_resena(entry, texto_html, enlace_juego=""):
    comentario = desempaquetar_url_steam((entry.get("comments") or "").strip())
    if _es_url_resena_valida(comentario):
        return comentario

    link_entry = desempaquetar_url_steam((entry.get("link") or "").strip())
    if _es_url_resena_valida(link_entry):
        return link_entry

    urls = re.findall(r"https?://[^\s\"'<>)\]]+", texto_html or "")
    for u in urls:
        limpia = desempaquetar_url_steam(u)
        if _es_url_resena_valida(limpia):
            return limpia

    return ""


def extraer_titulo_limpio(titulo_raw, enlace):
    titulo = (titulo_raw or "").strip()
    if not titulo or titulo.lower() == "featured":
        match_slug = re.search(
            r"store\.steampowered\.com/app/\d+/([^/?#]+)", enlace or ""
        )
        if match_slug:
            return match_slug.group(1).replace("_", " ").replace("-", " ")[:256]
    return (titulo or "Nueva publicacion")[:256]


def deduplicar_texto_repetido(texto):
    limpio = " ".join((texto or "").split()).strip()
    if not limpio:
        return ""

    mitad = len(limpio) // 2
    for delta in range(-25, 26):
        corte = mitad + delta
        if 20 < corte < len(limpio) - 10:
            parte_a = limpio[:corte].strip(" .;-")
            parte_b = limpio[corte:].strip(" .;-")
            if parte_a and parte_a.lower() == parte_b.lower():
                limpio = limpio[:corte].strip()
                break

    segmentos = [
        s.strip() for s in re.split(r"(?<=[.!?])\s+", limpio) if s.strip()
    ]
    resultado = []
    claves_vistas = set()
    for seg in segmentos:
        clave = re.sub(r"[^a-z0-9áéíóúñ]+", "", seg.lower())
        if len(clave) >= 15 and clave in claves_vistas:
            continue
        if (
            resultado
            and re.sub(r"[^a-z0-9áéíóúñ]+", "", resultado[-1].lower()) == clave
        ):
            continue
        resultado.append(seg)
        if len(clave) >= 15:
            claves_vistas.add(clave)

    return " ".join(resultado).strip()


def limpiar_html(
    texto,
    url_resena="",
    incluir_leer_resena=False,
    etiqueta_enlace="Juego Hispano",
    frase_previa="Leer reseña completa en",
):
    raw = texto or ""

    def reemplazar_link(match):
        href = desempaquetar_url_steam(match.group(1).strip())
        etiqueta = re.sub(r"<[^>]+>", "", match.group(2)).strip()
        etiqueta = desempaquetar_url_steam(etiqueta)
        if href.startswith(("http://", "https://")):
            if not etiqueta or etiqueta == href:
                return href
            return f"[{etiqueta}]({href})"
        return etiqueta

    con_links = re.sub(
        r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
        reemplazar_link,
        raw,
        flags=re.IGNORECASE | re.DOTALL,
    )

    limpio = re.sub(r"<[^>]+>", " ", con_links)
    limpio = re.sub(
        r"\b(?:Live)?\d+[.,]\d{2}\s*€|\$\s*\d+[.,]\d{2}",
        " ",
        limpio,
        flags=re.IGNORECASE,
    )

    def limpiar_md_link(match):
        texto_visible = desempaquetar_url_steam(match.group(1).strip())
        destino = desempaquetar_url_steam(match.group(2).strip())
        if destino.startswith(("http://", "https://")):
            if not texto_visible or texto_visible == destino:
                return destino
            return f"[{texto_visible}]({destino})"
        return texto_visible

    limpio = re.sub(
        r"\[([^\]]+)\]\((https?://[^\s)]+)\)", limpiar_md_link, limpio
    )
    limpio = " ".join(limpio.split())

    limpio = re.sub(
        r"\s*\.?\s*Leer\s+reseña\s+completa\s+en\s+\[[^\]]+\]\(https?://[^\s)]+\)\s*$",
        "",
        limpio,
        flags=re.IGNORECASE,
    ).strip()
    limpio = re.sub(
        r"\s*\.?\s*Leer\s+reseña\s+completa\s+en\s+Juego\s+Hispano\s*$",
        "",
        limpio,
        flags=re.IGNORECASE,
    ).strip()

    match_jh_link = re.search(
        r"(\[Juego\s+Hispano\]\(https?://[^\s)]+\))",
        limpio,
        flags=re.IGNORECASE,
    )
    if match_jh_link:
        limpio = limpio[: match_jh_link.end()]
    else:
        match_jh_texto = re.search(
            r"\bJuego\s+Hispano\b", limpio, flags=re.IGNORECASE
        )
        if match_jh_texto:
            limpio = limpio[: match_jh_texto.end()]

    limpio = deduplicar_texto_repetido(limpio)

    etiqueta = (etiqueta_enlace or "Juego Hispano").strip()
    frase = (frase_previa or "Leer reseña completa en").strip()
    if incluir_leer_resena and url_resena and url_resena.startswith("http"):
        if not re.search(
            rf"\[{re.escape(etiqueta)}\]\(https?://[^\s)]+\)",
            limpio,
            flags=re.IGNORECASE,
        ):
            limpio = re.sub(
                rf"(?:\s*\b{re.escape(frase)}\b)?\s*\b{re.escape(etiqueta)}\b\s*$",
                "",
                limpio,
                flags=re.IGNORECASE,
            ).strip()
            if limpio and limpio[-1] not in ".!?":
                limpio = f"{limpio}."
            sufijo = f" {frase} [{etiqueta}]({url_resena})"
            max_base = max(0, 600 - len(sufijo))
            limpio = f"{limpio[:max_base].rstrip()}{sufijo}"

    return limpio[:600]


def obtener_autor(entry, feed_cfg, texto_plano=""):
    if feed_cfg.get("autor"):
        return str(feed_cfg["autor"]).strip()[:256]
    if entry.get("author"):
        return str(entry.get("author")).strip()[:256]
    if entry.get("dc_creator"):
        return str(entry.get("dc_creator")).strip()[:256]
    if entry.get("authors") and isinstance(entry.get("authors"), list):
        nombre = entry["authors"][0].get("name")
        if nombre:
            return str(nombre).strip()[:256]

    match_autor = re.search(
        r"\b(?:Por|Autor|By)\s+([A-ZÁÉÍÓÚÑa-záéíóúñ0-9_.-]{2,30})",
        texto_plano,
    )
    if match_autor:
        return match_autor.group(1).strip()[:256]

    return ""


def obtener_fecha_texto(entry):
    tiempo = entry.get("published_parsed") or entry.get("updated_parsed")
    if tiempo:
        try:
            dt = datetime(*tiempo[:6], tzinfo=timezone.utc)
            return dt.strftime("%d/%m/%Y %H:%M UTC")
        except Exception:
            pass
    return datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")


def web(method, url, **kwargs):
    nio.available(url)
    for attempt in (1, 2):
        try:
            resp = requests.request(method, url, **kwargs)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 2:
                raise
            time.sleep(2)
            continue
        if resp.status_code not in (429, 500, 502, 503, 504):
            return resp
        resp.close()
        wait = nio.delay(resp.headers.get("Retry-After"), attempt)
        if wait > 10 or attempt == 2:
            if resp.status_code == 429:
                nio.pause_host(url, wait)
            resp.raise_for_status()
        time.sleep(wait)


def url_imagen_accesible(url):
    if not url or not isinstance(url, str):
        return False
    url = url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return False
    started = time.monotonic()
    try:
        resp = web("HEAD", 
            url, headers=HEADERS_WEB, timeout=6, allow_redirects=True
        )
        if resp.status_code == 200:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "image" in ctype or not ctype:
                return True
        if resp.status_code in (403, 405):
            rget = web("GET", 
                url,
                headers=HEADERS_WEB,
                timeout=8,
                stream=True,
                allow_redirects=True,
            )
            ok = rget.status_code == 200 and "image" in (
                rget.headers.get("Content-Type") or ""
            ).lower()
            rget.close()
            return ok
    except Exception as exc:
        warning("url_imagen_accesible", exc, started)
        return False
    return False


def buscar_imagen_por_appid_en_texto(texto_y_enlace):
    matches = re.findall(
        r"https?://store\.steampowered\.com/app/(\d+)",
        texto_y_enlace or "",
        flags=re.IGNORECASE,
    )
    for appid in matches:
        header_url = (
            f"https://shared.akamai.steamstatic.com/"
            f"store_item_assets/steam/apps/{appid}/header.jpg"
        )
        if url_imagen_accesible(header_url):
            return header_url
    return None


def extraer_posible_juego(titulo, descripcion_limpia):
    texto_titulo = (titulo or "").strip()

    if ":" in texto_titulo:
        tras_dos_puntos = texto_titulo.split(":", 1)[1].strip()
        candidato_colon = re.split(
            r"\b(?:para\s+pc|para\s+android|para\s+ios|para\s+steam|para\s+xbox|para\s+nintendo|para\s+ps\d?|en\s+pc|en\s+steam|en\s+epic|en\s+xbox|en\s+nintendo|en\s+humble|al\s+\d+\s*%|con\s+\d+\s*%)\b",
            tras_dos_puntos,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        candidato_colon = re.sub(r"\s+", " ", candidato_colon).strip(" :.-|.,")
        if len(candidato_colon) >= 2:
            return candidato_colon[:80]

    base = f"{texto_titulo} {descripcion_limpia or ''}".strip()
    base = re.sub(r"https?://\S+", " ", base)
    base = re.sub(
        r"\b(?:juego\s+gratuito(?:\s+de\s+la\s+semana)?|probable\s+)?(?:fallo\s+de\s+precio|error\s+de\s+precio|oferta|descuento|gratis|bundle|pack|clave|key)s?\s*:?",
        " ",
        base,
        flags=re.IGNORECASE,
    )
    base = re.split(
        r"\b(?:para\s+steam|en\s+steam|en\s+epic|en\s+humble|en\s+xbox|en\s+nintendo|al\s+\d+\s*%|con\s+\d+\s*%)\b",
        base,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    candidato = re.sub(r"\s+", " ", base).strip(" :.-|.,")
    if len(candidato) >= 3:
        return candidato[:80]
    return ""


def buscar_imagen_en_steam(consulta_juego):
    if not consulta_juego:
        return None
    started = time.monotonic()
    try:
        q = urllib.parse.quote(consulta_juego)
        url = (
            f"https://store.steampowered.com/api/storesearch/"
            f"?term={q}&l=spanish&cc=US"
        )
        resp = web("GET", url, headers=HEADERS_WEB, timeout=8)
        if not resp.ok:
            return None
        data = resp.json()
        items = data.get("items") or []
        if items:
            appid = items[0].get("id")
            if appid:
                header_url = (
                    f"https://shared.akamai.steamstatic.com/"
                    f"store_item_assets/steam/apps/{appid}/header.jpg"
                )
                if url_imagen_accesible(header_url):
                    return header_url
            tiny = items[0].get("tiny_image")
            if tiny and url_imagen_accesible(tiny):
                return tiny
    except Exception as exc:
        warning("buscar_imagen_en_steam", exc, started)
    return None


def buscar_og_image_en_url(url_objetivo):
    if not url_objetivo or not url_objetivo.startswith("http"):
        return None
    started = time.monotonic()
    try:
        resp = web("GET", 
            url_objetivo,
            headers=HEADERS_WEB,
            timeout=8,
            allow_redirects=True,
        )
        if not resp.ok:
            return None
        og_match = re.search(
            r'<meta[^>]+(?:property|name)=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            resp.text,
            re.IGNORECASE,
        )
        if not og_match:
            og_match = re.search(
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']og:image["\']',
                resp.text,
                re.IGNORECASE,
            )
        if og_match:
            candidata = og_match.group(1).strip()
            if url_imagen_accesible(candidata):
                return candidata
    except Exception as exc:
        warning("buscar_og_image_en_url", exc, started)
    return None


def obtener_imagen_desde_lista(feed_cfg, rotacion_state, cambios_rotacion_ref):
    lista_imgs = feed_cfg.get("imagenes")
    if not isinstance(lista_imgs, list) or not lista_imgs:
        return None
    urls_validas = [
        str(u).strip() for u in lista_imgs if str(u).strip().startswith("http")
    ]
    if not urls_validas:
        return None

    modo_aleatorio = bool(feed_cfg.get("imagenes_aleatorias", False))
    if modo_aleatorio:
        candidatas = urls_validas.copy()
        random.shuffle(candidatas)
        for url in candidatas:
            if url_imagen_accesible(url):
                return url
        return None

    clave_feed = str(
        feed_cfg.get("nombre") or feed_cfg.get("rss_url") or "default"
    )
    idx_base = int(rotacion_state.get(clave_feed, 0)) % len(urls_validas)
    for offset in range(len(urls_validas)):
        idx = (idx_base + offset) % len(urls_validas)
        candidata = urls_validas[idx]
        if url_imagen_accesible(candidata):
            rotacion_state[clave_feed] = (idx + 1) % len(urls_validas)
            cambios_rotacion_ref[0] = True
            return candidata
    return None


def obtener_imagen_plataforma(texto_completo, feed_cfg):
    mapa = feed_cfg.get("imagenes_plataforma")
    if not isinstance(mapa, dict):
        return None
    txt = (texto_completo or "").lower()
    plataformas = [
        ("epic", ["epic games", "store.epicgames.com", " en epic", "epic:"]),
        ("xbox", ["xbox", "game pass"]),
        ("nintendo", ["nintendo", "switch"]),
        ("playstation", ["playstation", "ps4", "ps5"]),
    ]
    for clave, keywords in plataformas:
        if any(k in txt for k in keywords):
            url = (mapa.get(clave) or "").strip()
            if url and url_imagen_accesible(url):
                return url
    return None


def obtener_imagen(
    entry,
    enlace,
    feed_cfg,
    rotacion_state,
    cambios_rotacion_ref,
    titulo_limpio="",
    resumen_limpio="",
):
    if "media_content" in entry and entry.media_content:
        url = entry.media_content[0].get("url")
        if url and url_imagen_accesible(url):
            return url
    if "media_thumbnail" in entry and entry.media_thumbnail:
        url = entry.media_thumbnail[0].get("url")
        if url and url_imagen_accesible(url):
            return url

    for coleccion in (entry.get("enclosures", []), entry.get("links", [])):
        for item in coleccion:
            if item.get("type", "").startswith("image/") and item.get("href"):
                if url_imagen_accesible(item["href"]):
                    return item["href"]

    bloques_html = [
        entry.get("summary", ""),
        entry.get("description", ""),
    ]
    if "content" in entry:
        bloques_html.extend(c.get("value", "") for c in entry.content)

    texto_completo = " ".join(bloques_html)
    match_img = re.search(
        r'<img[^>]+(?:data-src|data-lazy-src|src)=["\']([^"\']+)["\']',
        texto_completo,
        re.IGNORECASE,
    )
    if match_img and match_img.group(1).startswith("http"):
        if url_imagen_accesible(match_img.group(1)):
            return match_img.group(1)

    img_appid = buscar_imagen_por_appid_en_texto(f"{enlace or ''} {texto_completo}")
    if img_appid:
        return img_appid

    if feed_cfg.get("buscar_imagen_juego", True):
        posible_juego = extraer_posible_juego(titulo_limpio, resumen_limpio)
        img_steam = buscar_imagen_en_steam(posible_juego)
        if img_steam:
            return img_steam

    urls_en_texto = re.findall(r"https?://[^\s\"'<>)\]]+", texto_completo)
    for u in urls_en_texto:
        if "steamcommunity.com" in u or "facebook.com" in u:
            continue
        og = buscar_og_image_en_url(u)
        if og:
            return og

    if enlace and "steamcommunity.com/groups/" not in enlace:
        og_principal = buscar_og_image_en_url(enlace)
        if og_principal:
            return og_principal

    img_plat = obtener_imagen_plataforma(
        f"{titulo_limpio} {resumen_limpio} {texto_completo}", feed_cfg
    )
    if img_plat:
        return img_plat

    usar_lista_fallback = feed_cfg.get("rotar_en_fallback", True)
    if usar_lista_fallback:
        img_lista = obtener_imagen_desde_lista(
            feed_cfg, rotacion_state, cambios_rotacion_ref
        )
        if img_lista:
            return img_lista

    img_defecto = (
        feed_cfg.get("imagen_defecto") or IMAGEN_ULTIMO_RECURSO
    ).strip()
    if img_defecto and url_imagen_accesible(img_defecto):
        return img_defecto

    return img_defecto or None


def leer_rss(url):
    def parse(data):
        parsed = feedparser.parse(io.BytesIO(data), response_headers={"content-location": url.split("?")[0], "content-type": "application/xml"})
        if parsed.bozo or not parsed.version or not parsed.entries:
            raise ValueError()
        return parsed.entries
    return nio.read(url, HEADERS_WEB, decode=parse, op="rss")


def snapshot(entry):
    fields = ("id", "link", "title", "summary", "description", "content", "comments",
              "media_content", "media_thumbnail", "links", "author", "authors",
              "dc_creator", "published_parsed", "updated_parsed")
    return {k: entry[k] for k in fields if k in entry}


def claves(e):
    text = " ".join([e.get("summary", ""), e.get("description", ""),
                     " ".join(c.get("value", "") for c in e.get("content", []))])
    return obtener_clave_principal(e, text), obtener_claves_equivalentes(e, text)


@monitored
def main(run):
    bot_token = None if run.dry else required("DISCORD_BOT_TOKEN")
    feeds = json.loads(required("FEEDS_JSON"))
    if not isinstance(feeds, list) or not feeds:
        raise ValueError()
    solo_semilla = (
        os.environ.get("SEMILLA_SIN_ENVIAR", "false").lower() == "true"
    )

    run.step("publicador", "historial")
    if not run.dry and not solo_semilla and not Path(HISTORIAL_FILE).exists() and os.getenv("INIT_HISTORY") != "true":
        raise HistorialInvalido()
    delivery = nio.Delivery(run, "publicador", bot_token)
    queue_file = "cola_rss.json"
    queue = nio.load(queue_file, dict)
    if any(not isinstance(v, list) or any(not isinstance(e, dict) for e in v) for v in queue.values()):
        raise HistorialInvalido()
    historial_por_feed = cargar_historial_agrupado(HISTORIAL_FILE)
    historial_previo_global = historial_por_feed.get("Historial previo", [])
    log_envios = cargar_lista_json(LOG_FILE)
    rotacion_state = nio.load(ROTACION_FILE, dict)
    if any(type(v) is not int or v < 0 for v in rotacion_state.values()):
        raise HistorialInvalido()
    used = set()

    for index, feed_cfg in enumerate(feeds, 1):
        scope = f"feed-{index}"
        with run.isolate(scope, "configurar"):
            nombre_feed_actual = str(
                feed_cfg.get("nombre") or "Feed sin nombre"
            ).strip()

            if not feed_cfg.get("activo", True):
                run.log(result="inactivo")
                continue

            lista_historial_feed = historial_por_feed.setdefault(
                nombre_feed_actual, []
            )
            historial_set_feed = construir_set_feed(
                lista_historial_feed, historial_previo_global
            )

            if not nombre_feed_actual or nombre_feed_actual in used:
                raise ValueError()
            used.add(nombre_feed_actual)
            dest = str(feed_cfg["channel_id"])
            ruta_individual = ruta_log_feed(nombre_feed_actual)
            log_local = cargar_lista_json(ruta_individual)
            run.step(scope, "leer_rss")
            entries = leer_rss(feed_cfg["rss_url"])
            pending = []
            for raw in queue.get(nombre_feed_actual, []) + [snapshot(e) for e in reversed(entries)]:
                e = feedparser.FeedParserDict(raw)
                key, equivalents = claves(e)
                if not key:
                    run.errors += 1
                    run.log(result="sin_clave")
                    continue
                if not ya_registrado(equivalents, historial_set_feed):
                    pending.append(raw)
                    historial_set_feed.update(equivalents)
            queue[nombre_feed_actual] = pending
            if solo_semilla and not run.dry:
                for raw in pending:
                    lista_historial_feed.append(claves(feedparser.FeedParserDict(raw))[0])
                    run.seed += 1
                pending.clear()
                nio.save(HISTORIAL_FILE, historial_por_feed)
                nio.save(queue_file, queue)
                continue
            if not run.dry:
                nio.save(queue_file, queue)
            count = 0
            for raw in pending.copy():
                if count >= 5 or delivery.stop or dest in delivery.blocked:
                    break
                run.step(scope, "preparar")
                entry = feedparser.FeedParserDict(raw)
                clave_principal, _ = claves(entry)
                uid = entry.get("id") or entry.get("link") or clave_principal
                trial = rotacion_state.copy()
                cambios_rotacion = [False]
                bloque_raw = " ".join([
                    entry.get("summary", ""),
                    entry.get("description", ""),
                    " ".join(c.get("value", "") for c in entry.get("content", [])),
                ])

                enlace = extraer_enlace_juego(entry, bloque_raw)
                url_resena = extraer_enlace_resena(entry, bloque_raw, enlace)
                incluir_leer_resena = bool(
                    feed_cfg.get("incluir_leer_resena", False)
                )
                titulo = extraer_titulo_limpio(entry.get("title"), enlace)
                resumen = limpiar_html(
                    bloque_raw,
                    url_resena=url_resena,
                    incluir_leer_resena=incluir_leer_resena,
                    etiqueta_enlace=feed_cfg.get("etiqueta_enlace") or "Juego Hispano",
                    frase_previa=feed_cfg.get("frase_enlace") or "Leer reseña completa en",
                )
                imagen = obtener_imagen(
                    entry,
                    enlace,
                    feed_cfg,
                    trial,
                    cambios_rotacion,
                    titulo_limpio=titulo,
                    resumen_limpio=resumen,
                )
                autor = obtener_autor(entry, feed_cfg, bloque_raw)
                fecha_texto = obtener_fecha_texto(entry)
                base_pie = str(
                    feed_cfg.get("pie_pagina") or "Publicado en Juego Hispano"
                ).strip()
                pie_texto = f"{base_pie} • {fecha_texto}"[:2048]
                color_embed = parsear_color(
                    feed_cfg.get("color"), defecto=7225568
                )
                pie_icono = (
                    feed_cfg.get("pie_icono") or "https://i.imgur.com/2osEkLR.png"
                ).strip()

                footer_obj = {"text": pie_texto}
                if pie_icono:
                    footer_obj["icon_url"] = pie_icono

                embed = {
                    "title": titulo,
                    "url": enlace,
                    "description": resumen,
                    "color": color_embed,
                    "footer": footer_obj,
                }
                if autor:
                    embed["author"] = {"name": autor}
                if imagen:
                    embed["image"] = {"url": imagen}

                payload = {
                    "content": feed_cfg.get("mencion", "") if count == 0 else "",
                    "embeds": [embed],
                }

                def registrar(message_id):
                    lista_historial_feed.append(clave_principal)
                    nio.save(HISTORIAL_FILE, historial_por_feed)
                    pending.remove(raw)
                    nio.save(queue_file, queue)
                    registro = {"fecha_envio_utc": datetime.now(timezone.utc).isoformat(),
                                "feed": nombre_feed_actual, "channel_id": dest, "titulo": titulo,
                                "enlace": enlace, "uid": uid, "message_id": message_id}
                    log_envios.append(registro)
                    log_local.append(registro)
                    nio.save(LOG_FILE, log_envios[-2000:])
                    nio.save(ruta_individual, log_local[-1000:])
                    if cambios_rotacion[0]:
                        rotacion_state.update(trial)
                        nio.save(ROTACION_FILE, rotacion_state)

                if delivery.send(dest, f"{nombre_feed_actual}::{clave_principal}", payload, registrar):
                    count += 1
                    if run.dry:
                        rotacion_state.update(trial)


if __name__ == "__main__":
    raise SystemExit(main())

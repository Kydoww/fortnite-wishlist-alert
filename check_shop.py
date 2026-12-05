#!/usr/bin/env python3
"""
Fortnite wishlist -> Telegram alert.

Lit ta wishlist publique Fortnite.gg, la compare à la boutique Fortnite du
moment et t'envoie un message Telegram (nom, image, prix en V-Bucks) quand un
élément de ta wishlist est en vente. Un même élément n'est notifié qu'une fois
par apparition en boutique.

Sources (vérifiées le 05/12/2026) :
  - Wishlist  : https://fortnite.gg/wishlist?id=<ID>  -> variable JS ThisItems=[...]
  - Boutique  : https://fortnite.gg/shop               -> <a class='fn-item-wrap' data-id=...>
  - Catalogue : https://fortnite.gg/data/items/all.en.js (noms/types, pour le mode secours)
  - Secours   : https://fortnite-api.com/v2/shop (API publique gratuite, sans clé)

Variables d'environnement :
  FNGG_WISHLIST_ID     ID (ou URL complète) de ta wishlist. Plusieurs : séparés par des virgules.
  TELEGRAM_BOT_TOKEN   token donné par @BotFather
  TELEGRAM_CHAT_ID     ton chat id

Usage :
  python check_shop.py            # exécution normale
  python check_shop.py --dry-run  # affiche sans envoyer ni sauvegarder
  python check_shop.py --test     # envoie un message de test Telegram
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

try:  # imite l'empreinte TLS de Chrome : passe beaucoup mieux la protection Cloudflare
    from curl_cffi import requests as cffi_requests
except ImportError:  # pragma: no cover
    cffi_requests = None

BASE = "https://fortnite.gg"
FNAPI_SHOP = "https://fortnite-api.com/v2/shop"
STATE_FILE = Path(os.environ.get("STATE_FILE", Path(__file__).with_name("state.json")))
TZ = ZoneInfo("Europe/Paris")

# Un élément absent de la boutique pendant au moins ce délai est considéré
# comme "parti" : s'il revient ensuite, c'est une nouvelle apparition.
GONE_AFTER_SECONDS = 3 * 3600
# True : chaque vérification annonce TOUS les items de la wishlist en boutique,
# même déjà signalés (avec la mention "Toujours en boutique, Nᵉ jour").
# False : un item n'est annoncé qu'une fois par apparition.
ANNOUNCE_EVERY_RUN = True
# Alerte Telegram si les sources échouent autant de fois d'affilée.
FAIL_ALERT_THRESHOLD = 6

# Types Fortnite.gg -> types fortnite-api.com (déduits en croisant la boutique du 05/12/2026).
# Utilisé uniquement en mode secours (correspondance par nom).
TYPE_MAP = {
    1: {"outfit"}, 2: {"backpack"}, 3: {"pickaxe"}, 4: {"glider"}, 6: {"emote"},
    7: {"wrap"}, 10: {"emoji"}, 12: {"loadingscreen"}, 14: {"bundle"},
    17: {"body", "wheel"}, 18: {"skin"}, 19: {"wheel", "body"}, 20: {"tracks"},
    22: {"drum"}, 31: {"shoe"}, 32: {"sidekick"},
}

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def log(*a):
    print(datetime.now(TZ).strftime("[%H:%M:%S]"), *a, flush=True)


# --------------------------------------------------------------------------- HTTP

class FortniteGG:
    def __init__(self):
        if cffi_requests:
            self.s = cffi_requests.Session(impersonate="chrome")
        else:
            self.s = requests.Session()
            self.s.headers["User-Agent"] = UA
        self.s.headers.update({"Accept-Language": "en-US,en;q=0.9"})

    def get(self, path: str, binary: bool = False, tries: int = 3):
        url = path if path.startswith("http") else BASE + path
        last = None
        for i in range(tries):
            try:
                r = self.s.get(url, timeout=30)
                if r.status_code == 200:
                    return r.content if binary else r.text
                last = f"HTTP {r.status_code}"
            except Exception as e:  # réseau, TLS...
                last = repr(e)
            time.sleep(2 * (i + 1))
        raise RuntimeError(f"{url} -> {last}")


# --------------------------------------------------------------------------- parsing

def parse_wishlist_ids(page: str) -> list[int]:
    m = re.search(r"ThisItems\s*=\s*\[([\d,\s]*)\]", page)
    if not m:
        raise ValueError("ThisItems introuvable (wishlist privée, ID invalide, ou page modifiée)")
    return [int(x) for x in m.group(1).split(",") if x.strip()]


def parse_catalog_url(page: str) -> str | None:
    m = re.search(r"/data/items/all\.en\.js\?v=\d+", page)
    return m.group(0) if m else None


def parse_catalog(js: str) -> dict[int, tuple[int, str]]:
    out = {}
    for m in re.finditer(r'\{id:(\d+),type:(\d+)[^{}]*?name:"((?:[^"\\]|\\.)*)"', js):
        name = json.loads('"' + m.group(3) + '"')
        out[int(m.group(1))] = (int(m.group(2)), name)
    return out


def parse_price(txt: str) -> int | None:
    digits = re.sub(r"[^\d]", "", txt or "")
    if not digits or "$" in (txt or ""):
        return None
    return int(digits)


def parse_shop(page: str) -> dict[int, dict]:
    soup = BeautifulSoup(page, "html.parser")
    shop: dict[int, dict] = {}
    for a in soup.select("a.fn-item-wrap[data-id]"):
        try:
            iid = int(a["data-id"])
        except ValueError:
            continue
        if iid in shop:
            continue
        name_el = a.select_one(".fn-item-name")
        price_el = a.select_one(".fn-item-price")
        img_el = a.select_one("img.img")
        wrap = a.find_parent(class_="fn-item")
        ts_el = wrap.select_one(".js-bundle-countdown[data-ts]") if wrap else None
        price_txt = price_el.get_text(" ", strip=True) if price_el else ""
        shop[iid] = {
            "name": name_el.get_text(strip=True) if name_el else f"Item {iid}",
            "price": parse_price(price_txt),
            "price_text": price_txt,
            "image": BASE + img_el["src"] if img_el and img_el.get("src", "").startswith("/") else (img_el.get("src") if img_el else None),
            "out_ts": int(ts_el["data-ts"]) if ts_el else None,
        }
    if not shop:
        raise ValueError("aucun article trouvé sur la page boutique (structure modifiée ?)")
    return shop


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s.replace("’", "'")).strip().lower()


def match_fnapi(shop_json: dict, wishlist: dict[int, tuple[int, str]]) -> dict[int, dict]:
    """Mode secours : correspondance nom + type avec fortnite-api.com."""
    candidates: dict[str, list[tuple[str, dict, dict]]] = {}
    for e in shop_json.get("data", {}).get("entries", []):
        b = e.get("bundle")
        if b and b.get("name"):
            candidates.setdefault(norm(b["name"]), []).append(("bundle", e, {"images": {"icon": b.get("image")}}))
        for key in ("brItems", "tracks", "instruments", "cars", "legoKits"):
            for it in e.get(key) or []:
                name = it.get("name") or it.get("title")
                t = (it.get("type") or {}).get("value") or key
                candidates.setdefault(norm(name), []).append((t, e, it))
    hits = {}
    for iid, (gtype, name) in wishlist.items():
        allowed = TYPE_MAP.get(gtype)
        found = [c for c in candidates.get(norm(name), []) if allowed is None or c[0] in allowed]
        if not found:
            continue
        # préfère l'offre la plus "simple" (l'article seul plutôt qu'un pack)
        t, e, it = min(found, key=lambda c: sum(len(c[1].get(k) or []) for k in ("brItems", "tracks", "instruments", "cars", "legoKits")))
        imgs = it.get("images") or {}
        renders = (e.get("newDisplayAsset") or {}).get("renderImages") or [{}]
        image = (imgs.get("featured") or imgs.get("icon") or imgs.get("large")
                 or it.get("albumArt") or renders[0].get("image"))
        out = e.get("outDate")
        hits[iid] = {
            "name": name,
            "price": e.get("finalPrice"),
            "price_text": str(e.get("finalPrice")),
            "image": image,
            "out_ts": int(datetime.fromisoformat(out.replace("Z", "+00:00")).timestamp()) if out else None,
        }
    return hits


# --------------------------------------------------------------------------- Telegram

class Telegram:
    def __init__(self, token: str, chat_id: str, dry: bool = False):
        self.url = f"https://api.telegram.org/bot{token}/"
        self.chat_id = chat_id
        self.dry = dry

    def _post(self, method: str, data: dict, files=None):
        if self.dry:
            log(f"[dry-run] {method}: {data.get('caption') or data.get('text')}")
            return
        for i in range(3):
            r = requests.post(self.url + method, data=data, files=files, timeout=30)
            if r.ok:
                return
            if r.status_code == 429:
                time.sleep(int(r.json().get("parameters", {}).get("retry_after", 5)) + 1)
                continue
            if r.status_code < 500:
                raise RuntimeError(f"Telegram {method}: {r.status_code} {r.text[:300]}")
            time.sleep(3)
        raise RuntimeError(f"Telegram {method}: échec après 3 essais")

    def text(self, msg: str):
        self._post("sendMessage", {"chat_id": self.chat_id, "text": msg, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"})

    def photo(self, caption: str, image_bytes: bytes | None, image_url: str | None):
        base = {"chat_id": self.chat_id, "caption": caption, "parse_mode": "HTML"}
        try:
            if image_bytes:
                return self._post("sendPhoto", base, files={"photo": ("item.png", image_bytes)})
            if image_url:
                return self._post("sendPhoto", {**base, "photo": image_url})
        except RuntimeError as e:
            log("photo refusée, envoi texte seul :", e)
        self.text(caption)


def format_caption(iid: int, item: dict) -> str:
    name = html.escape(item["name"])
    if item.get("price") is not None:
        price = f"{item['price']:,}".replace(",", " ") + " V-Bucks"
    else:
        price = html.escape(item.get("price_text") or "prix inconnu")
    day = item.get("_day", 1)
    header = ("🛒 <b>De retour en boutique !</b>" if day <= 1
              else f"🔁 <b>Toujours en boutique</b> ({day}ᵉ jour)")
    lines = [header, "", f"<b>{name}</b>", f"💰 {price}"]
    if item.get("out_ts"):
        d = datetime.fromtimestamp(item["out_ts"] + 1, tz=timezone.utc).astimezone(TZ)
        jours = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
        lines.append(f"⏳ Dispo jusqu'au {jours[d.weekday()]} {d:%d/%m à %Hh%M}")
    lines.append(f'🔗 <a href="{BASE}/cosmetics?id={iid}">Voir sur Fortnite.gg</a>')
    return "\n".join(lines)


# --------------------------------------------------------------------------- état

def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except json.JSONDecodeError:
            log("state.json illisible, on repart de zéro")
    return {}


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, indent=1, ensure_ascii=False, sort_keys=True) + "\n")


# --------------------------------------------------------------------------- main

def wishlist_ids_from_env() -> list[str]:
    raw = os.environ.get("FNGG_WISHLIST_ID", "").strip()
    ids = re.findall(r"(?:id=)?(\d+)", raw)
    if not ids:
        sys.exit("FNGG_WISHLIST_ID manquant ou invalide (ex : 295199 ou https://fortnite.gg/wishlist?id=295199)")
    return ids


def daily_gate(target: str, state: dict) -> bool:
    """Mode quotidien : n'exécute qu'une fois par jour, à l'heure `target` (heure de Paris).
    GitHub ne connaît que l'heure UTC : le workflow se lance un peu avant 7h en hiver
    comme en été, et le script attend 7h00 pile."""
    h, m = map(int, target.split(":"))
    now = datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")
    if state.get("daily_done") == today:
        log(f"déjà fait aujourd'hui ({today}), rien à faire")
        return False
    at = now.replace(hour=h, minute=m, second=0, microsecond=0)
    wait = (at - now).total_seconds()
    if wait > 20 * 60:
        log(f"trop tôt ({now:%H:%M}), prochain passage")
        return False
    if wait > 0:
        log(f"attente jusqu'à {target} ({int(wait)} s)")
        time.sleep(wait)
    return True


def run(dry: bool = False, daily: str | None = None) -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not dry and (not token or not chat):
        sys.exit("TELEGRAM_BOT_TOKEN et TELEGRAM_CHAT_ID sont requis")
    tg = Telegram(token, chat, dry)
    gg = FortniteGG()
    state = load_state()
    state.setdefault("active", {})
    state.setdefault("catalog", {})
    if daily and not daily_gate(daily, state):
        return 0
    # en mode quotidien, une seule panne suffit pour être prévenu
    fail_threshold = 1 if daily else FAIL_ALERT_THRESHOLD
    now = int(time.time())
    errors: list[str] = []

    # 1. Wishlist ------------------------------------------------------------
    wl_ids: list[int] | None = None
    try:
        ids: set[int] = set()
        catalog_url = None
        for wid in wishlist_ids_from_env():
            page = gg.get(f"/wishlist?id={wid}")
            ids.update(parse_wishlist_ids(page))
            catalog_url = catalog_url or parse_catalog_url(page)
        wl_ids = sorted(ids)
        log(f"wishlist : {len(wl_ids)} éléments")
        # complète le cache nom/type (utile au mode secours) si de nouveaux IDs apparaissent
        missing = [i for i in wl_ids if str(i) not in state["catalog"]]
        if missing and catalog_url:
            try:
                cat = parse_catalog(gg.get(catalog_url))
                for i in missing:
                    if i in cat:
                        state["catalog"][str(i)] = list(cat[i])
            except Exception as e:
                log("catalogue indisponible (non bloquant) :", e)
        state["catalog"] = {k: v for k, v in state["catalog"].items() if int(k) in ids}
        state["wishlist_ids"] = wl_ids
    except Exception as e:
        errors.append(f"wishlist : {e}")
        wl_ids = state.get("wishlist_ids")
        log("wishlist indisponible, utilisation de la dernière copie :", e)
    if not wl_ids:
        errors.append("aucune wishlist connue")

    # 2. Boutique + 3. comparaison -----------------------------------------
    hits: dict[int, dict] | None = None
    source = None
    if wl_ids:
        try:
            shop = parse_shop(gg.get("/shop"))
            hits = {i: shop[i] for i in wl_ids if i in shop}
            source = "fortnite.gg"
            log(f"boutique fortnite.gg : {len(shop)} articles")
        except Exception as e:
            errors.append(f"boutique fortnite.gg : {e}")
            log("boutique fortnite.gg indisponible, secours fortnite-api.com :", e)
            try:
                r = requests.get(FNAPI_SHOP, timeout=30)
                r.raise_for_status()
                wl = {i: tuple(state["catalog"][str(i)]) for i in wl_ids if str(i) in state["catalog"]}
                hits = match_fnapi(r.json(), wl)
                source = "fortnite-api.com"
            except Exception as e2:
                errors.append(f"fortnite-api.com : {e2}")

    # 4. Notifications + 5. anti-doublon ------------------------------------
    sent = 0
    if hits is not None:
        log(f"source {source} : {len(hits)} élément(s) de la wishlist en boutique")
        for iid, item in hits.items():
            key = str(iid)
            entry = state["active"].get(key)
            if entry and not ANNOUNCE_EVERY_RUN:
                entry["last_seen"] = now
                continue
            item["_day"] = 1
            if entry:
                d0 = datetime.fromtimestamp(entry["first_seen"], TZ).date()
                d1 = datetime.fromtimestamp(now, TZ).date()
                item["_day"] = (d1 - d0).days + 1
            img_bytes = None
            if item.get("image") and item["image"].startswith(BASE):
                try:
                    img_bytes = gg.get(item["image"], binary=True)
                except Exception as e:
                    log("image non téléchargée :", e)
            try:
                tg.photo(format_caption(iid, item), img_bytes, None if img_bytes else item.get("image"))
            except Exception as e:
                errors.append(f"telegram : {e}")
                continue  # pas marqué comme notifié -> réessai au prochain passage
            if entry:
                entry["last_seen"] = now
            else:
                state["active"][key] = {"name": item["name"], "first_seen": now, "last_seen": now}
            sent += 1
            log("notifié :", item["name"])
        # oublie les éléments partis de la boutique depuis assez longtemps
        for key in list(state["active"]):
            if int(key) not in hits and now - state["active"][key]["last_seen"] >= GONE_AFTER_SECONDS:
                log("sorti de la boutique :", state["active"][key]["name"])
                del state["active"][key]

    # Santé du système -------------------------------------------------------
    ok = hits is not None
    if ok:
        if state.get("fail_count", 0) >= fail_threshold:
            tg.text("✅ Surveillance Fortnite rétablie.")
        state["fail_count"] = 0
        if daily:
            state["daily_done"] = datetime.now(TZ).strftime("%Y-%m-%d")
    else:
        state["fail_count"] = state.get("fail_count", 0) + 1
        if state["fail_count"] == fail_threshold:
            try:
                tg.text("⚠️ Surveillance Fortnite en panne depuis plusieurs passages :\n"
                        + html.escape("\n".join(errors)[:3000]))
            except Exception as e:
                log("alerte panne non envoyée :", e)
    # change une fois par semaine -> un commit hebdo garde le planning GitHub actif
    state["keepalive"] = datetime.now(timezone.utc).strftime("%G-W%V")

    for e in errors:
        log("ERREUR", e)
    if not dry:
        save_state(state)
    log(f"terminé : {sent} notification(s) envoyée(s)")
    return 0 if ok else 1


def main():
    args = set(sys.argv[1:])
    if "--test" in args:
        Telegram(os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]).text(
            "👋 Test réussi : ton alerte wishlist Fortnite est bien connectée.")
        log("message de test envoyé")
        return 0
    daily = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--daily=")), None)
    return run(dry="--dry-run" in args, daily=daily)


if __name__ == "__main__":
    sys.exit(main())

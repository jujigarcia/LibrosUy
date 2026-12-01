"""
Descuentos con tarjeta en las librerías de LibrosUy.

Lee las páginas oficiales de beneficios de los bancos, busca comercios que coincidan con
nuestras librerías y guarda el banco en store_discounts (el sitio muestra "Descuento con <banco>",
sin porcentaje: las condiciones cambian seguido y dependen de la tarjeta).

- Santander, Scotiabank e Itaú se leen automáticamente (source='auto').
- Si un banco falla, se conservan sus datos anteriores (no se borra nada).
- Las filas source='manual' (bancos cuyas páginas no se pueden leer) no se tocan.

Uso:
    python scrape_discounts.py            # actualiza la base
    python scrape_discounts.py --dry-run  # solo muestra qué encontró
"""
import html
import re
import sys
import unicodedata
from datetime import date
from difflib import SequenceMatcher

from db import get_db_connection
from scrapers.common import PoliteSession

# Words that don't identify a store ("Librería Difusión" == "Difusión", "Adagio Libros y Café" == "Adagio")
GENERIC_WORDS = {
    "libreria", "librerias", "libros", "libro", "tienda", "de", "del", "la", "las", "el", "los",
    "y", "cafe", "uruguay", "sucursal",
}
MIN_KEY_LENGTH = 4
FUZZY_THRESHOLD = 0.9


def store_key(name: str) -> str:
    """'Bookshop (Sucursal Rivera)' -> 'bookshop', 'Librería Difusión' -> 'difusion'."""
    text = re.sub(r"\(.*?\)", " ", name or "")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    words = [w for w in re.findall(r"[a-z0-9]+", text) if w not in GENERIC_WORDS]
    return " ".join(words)


def same_store(merchant_key: str, our_key: str) -> bool:
    if len(merchant_key) < MIN_KEY_LENGTH or len(our_key) < MIN_KEY_LENGTH:
        return False
    if merchant_key == our_key:
        return True
    return SequenceMatcher(None, merchant_key, our_key).ratio() >= FUZZY_THRESHOLD


# --- Bank readers: each returns the merchant names it currently lists -----------------------

def santander() -> tuple[str, list[str]]:
    # Category 24 = "Librería" (the full list has unrelated shops with similar names, e.g. "Isadora")
    url = "https://www.santander.com.uy/beneficios?categoria=24"
    page = PoliteSession("https://www.santander.com.uy").get(url).text
    names = re.findall(r"field--name-title[^>]*>\s*([^<]+?)\s*<", page)
    return url, [html.unescape(n) for n in names]


def scotiabank() -> tuple[str, list[str]]:
    url = "https://www.scotiabank.com.uy/Personas/Tarjetas/Beneficios/default"
    page = PoliteSession("https://www.scotiabank.com.uy").get(url).text
    today = date.today().isoformat()
    names = []
    for category, start, end, title in re.findall(
        r"pushBenefit\(\{\s*categoria:\s*'([^']*)'.*?desde:\s*'([^']*)',\s*hasta:\s*'([^']*)',\s*titulo:\s*'([^']*)'",
        page, re.S,
    ):
        # Bookstores only, and skip expired / not yet started benefits
        if "librer" in category.lower() and start <= today <= end:
            names.append(html.unescape(title))
    return url, names


def itau() -> tuple[str, list[str]]:
    # The feed has no categories: only exact name matches count for Itaú (see EXACT_ONLY)
    url = "https://www.itau.com.uy/inst/aci/inst_camp.xml"
    xml = PoliteSession("https://www.itau.com.uy").get(url).text
    names = re.findall(r"<subtitulo><!\[CDATA\[(.*?)\]\]></subtitulo>", xml, re.S)
    # Items without a subtitle: "25% menos en Mosca" -> "Mosca"
    for title in re.findall(r"<titulo><!\[CDATA\[(.*?)\]\]></titulo>", xml, re.S):
        found = re.search(r"\ben\s+(.+)$", html.unescape(title).strip())
        if found:
            names.append(found.group(1))
    return "https://www.itau.com.uy/inst/beneficios.html", [html.unescape(n).strip() for n in names]


BANKS = {"Santander": santander, "Scotiabank": scotiabank, "Itaú": itau}
# Banks whose list isn't limited to bookstores: no fuzzy matching, to avoid look-alike shops
EXACT_ONLY = {"Itaú"}


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    with get_db_connection(direct=True) as conn:
        stores = conn.execute("SELECT bookstore_id, name FROM bookstores WHERE is_active").fetchall()
        keys = [(store_id, name, store_key(name)) for store_id, name in stores]

        failed = 0
        for bank, reader in BANKS.items():
            try:
                source_url, merchants = reader()
            except Exception as exc:  # keep last week's data for this bank
                print(f"[{bank}] ERROR: {exc}")
                failed += 1
                continue
            if not merchants:
                print(f"[{bank}] ERROR: la página no listó comercios (¿cambió el formato?)")
                failed += 1
                continue

            merchant_keys = {store_key(m) for m in merchants}
            if bank in EXACT_ONLY:
                matches = [(store_id, name) for store_id, name, key in keys
                           if len(key) >= MIN_KEY_LENGTH and key in merchant_keys]
            else:
                matches = [(store_id, name) for store_id, name, key in keys
                           if any(same_store(mk, key) for mk in merchant_keys)]
            print(f"[{bank}] {len(merchants)} comercios, {len(matches)} librerías nuestras: "
                  + (", ".join(name for _, name in matches) or "ninguna"))
            if dry_run:
                continue

            conn.execute("DELETE FROM store_discounts WHERE bank = %s AND source = 'auto'", (bank,))
            for store_id, _ in matches:
                conn.execute("""
                    INSERT INTO store_discounts (bookstore_id, bank, source, source_url)
                    VALUES (%s, %s, 'auto', %s)
                    ON CONFLICT (bookstore_id, bank) DO UPDATE SET updated_at = now(), source_url = EXCLUDED.source_url
                """, (store_id, bank, source_url))
            conn.commit()
    return 1 if failed == len(BANKS) else 0


if __name__ == "__main__":
    sys.exit(main())

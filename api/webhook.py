import json, os, sys, time, urllib.error, urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
sys.path.insert(0, os.path.dirname(__file__))
from _parser import KATEGORI, WIB, baca, waktu

def http(url, data=None, method=None, headers={}):
    req = urllib.request.Request(url, None if data is None else json.dumps(data).encode(),
                                 {"Content-Type": "application/json", **headers}, method=method)
    with urllib.request.urlopen(req, timeout=8) as r:
        isi = r.read()
    return json.loads(isi) if isi else None

def q(sql, args=()):
    # satu koneksi per query; prepare_threshold=None aman untuk koneksi pooled Neon
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, prepare_threshold=None) as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else []

def simpan_sesi(chat, d):
    q("insert into sesi values (%s,%s) on conflict (chat_id) do update set draf=excluded.draf", (chat, Jsonb(d)))

def ulang(fn):
    for coba in range(3):
        try:
            return fn()
        except urllib.error.HTTPError:
            raise  # ditolak, percuma diulang
        except OSError as e:
            if coba == 2: raise
            print("Ulangi Telegram:", repr(e))
            time.sleep(0.5)

def tg(method, **data):
    return ulang(lambda: http(f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/{method}", data))

def kirim(chat, teks, tombol=None):
    extra = {"reply_markup": {"inline_keyboard": [[{"text": a, "callback_data": b}] for a, b in tombol]}} if tombol else {}
    tg("sendMessage", chat_id=chat, text=teks, **extra)

def lanjut(chat, d, unit):
    """Tanyakan satu hal yang kurang, atau tampilkan ringkasan."""
    kosong = [n for n in d["unit"] if not (unit[n]["jalur"] or d["jalur_unit"].get(n) or d.get("jalur"))]
    tombol = None
    if not d["unit"]: d["tanya"], q = "unit", "Nomor unit (lambung) berapa? Contoh: 117 120"
    elif not d.get("kategori"):
        d["tanya"], q = "kategori", "Apa masalahnya?"
        tombol = [(k, f"k:{i}") for i, (k, _) in enumerate(KATEGORI)]
    elif not d.get("waktu"):
        d["tanya"], q = "waktu", "Kapan kejadiannya? Contoh: jam 06.30, atau kemarin jam 17.00, atau 3/1/2027 jam 08.00"
        tombol = [("Baru saja", "w:kini")]
    elif not d.get("lokasi"): d["tanya"], q = "lokasi", "Di mana lokasinya?"
    elif kosong: d["tanya"], q = "jalur", f"Unit {kosong[0]} melayani jalur apa saat itu?"
    elif not d["foto"]: d["tanya"], q = "foto", "Kirim foto atau screenshot buktinya."
    else:
        d["tanya"] = None
        baris = [f"- {n} (jalur {jalur_dari(d, unit, n)})" for n in d["unit"]]
        w = datetime.fromisoformat(d["waktu"]).strftime("%d/%m/%Y %H.%M")
        q = "Periksa aduan:\n" + "\n".join(baris) + f"\nMasalah: {d['kategori']}\nWaktu: {w} WIB\nLokasi: {d['lokasi']}\nFoto: {len(d['foto'])}"
        tombol = [("Kirim", "kirim"), ("Kirim anonim", "anon"), ("Perbaiki unit", "fix:unit"),
                  ("Perbaiki masalah", "fix:kategori"), ("Perbaiki waktu", "fix:waktu"),
                  ("Perbaiki lokasi", "fix:lokasi"), ("Batal", "batal")]
    simpan_sesi(chat, d)  # disimpan setelah d["tanya"] ditentukan
    kirim(chat, q, tombol)

def jalur_dari(d, unit, n):
    # cadangan/OFF: pakai jawaban pelapor
    return unit[n]["jalur"] or d["jalur_unit"].get(n) or d.get("jalur")

def simpan(d, unit, pelapor, sumber="telegram"):
    # satu transaksi: laporan dan rinciannya tersimpan semua atau tidak sama sekali
    with psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None) as c:
        nomor = c.execute("insert into laporan(sumber,waktu_kejadian,lokasi,kategori,keterangan,foto,pelapor) "
            "values (%s,%s,%s,%s,%s,%s,%s) returning id", (sumber, d["waktu"], d["lokasi"], d["kategori"],
            d["ket"], d["foto"], Jsonb(pelapor) if pelapor else None)).fetchone()[0]
        for n in d["unit"]:
            cek = unit[n]["status"] != "SO" or bool(d.get("jalur") and unit[n]["jalur"] and d["jalur"] != unit[n]["jalur"])
            c.execute("insert into laporan_unit(laporan_id,no_lambung,jalur,perlu_cek) values (%s,%s,%s,%s)",
                      (nomor, n, jalur_dari(d, unit, n), cek))
    return nomor

def proses(up):
    cb = up.get("callback_query")
    msg = cb["message"] if cb else up.get("message")
    if not msg: return
    if msg["chat"]["type"] != "private":
        if (msg.get("text") or "").startswith("/idgrup"):
            kirim(msg["chat"]["id"], f"ADMIN_CHAT_ID: {msg['chat']['id']}")
        return
    chat = msg["chat"]["id"]
    if cb: tg("answerCallbackQuery", callback_query_id=cb["id"])
    teks = "" if cb else (msg.get("text") or msg.get("caption") or "").strip()
    hapus = lambda: q("delete from sesi where chat_id=%s", (chat,))
    if teks in ("/start", "/batal") or (cb and cb["data"] == "batal"):
        hapus()
        return kirim(chat, "Kirim aduan beserta fotonya. Contoh: 117 120 telat berangkat dari Pakem jam 06.00\nKetik /batal untuk mengulang.")
    ada = q("select draf from sesi where chat_id=%s", (chat,))
    if cb and not ada: return kirim(chat, "Aduan itu sudah selesai. Silakan kirim yang baru.")
    d = ada[0]["draf"] if ada else {"unit": [], "jalur_unit": {}, "foto": [], "ket": "", "tanya": None}
    unit = {u["no_lambung"]: u for u in q("select * from unit")}
    kini = datetime.now(WIB)
    if cb:
        a = cb["data"]
        if a.startswith("k:"): d["kategori"] = KATEGORI[int(a[2:])][0]
        elif a == "w:kini": d["waktu"] = kini.isoformat()
        elif a.startswith("fix:"):
            f = a[4:]
            d[f] = [] if f == "unit" else None
        elif a in ("kirim", "anon"):
            if d["tanya"] is not None or not d["foto"]: return lanjut(chat, d, unit)
            dari = cb["from"]
            nomor = simpan(d, unit, None if a == "anon" else {"id": dari["id"], "nama": dari.get("first_name"), "username": dari.get("username")})
            hapus()
            return kirim(chat, f"Aduan #{nomor} diterima dan menunggu verifikasi admin. Terima kasih.")
    else:
        ulang_album = msg.get("media_group_id") and msg.get("media_group_id") == d.get("album")
        if msg.get("photo"):
            d["foto"].append(msg["photo"][-1]["file_id"])
            d["album"] = msg.get("media_group_id")
        if teks:
            d["ket"] = (d["ket"] + "\n" + teks).strip()
            tanya = d["tanya"]
            if tanya == "lokasi": d["lokasi"] = teks
            elif tanya == "jalur":
                j = teks.upper().replace("JALUR", "").strip()
                if j in {u["jalur"] for u in unit.values() if u["jalur"]}:
                    kosong = [n for n in d["unit"] if not (unit[n]["jalur"] or d["jalur_unit"].get(n))]
                    if kosong: d["jalur_unit"][kosong[0]] = j
            else:
                h = baca("unit " + teks if tanya == "unit" and teks.isdigit() else teks, set(unit))
                if tanya in (None, "unit", "foto"):
                    d["unit"] += [n for n in h["unit"] if n not in d["unit"]]
                    if h["asing"]: kirim(chat, "Nomor tidak ada di daftar: " + ", ".join(h["asing"]))
                for f in ("jalur", "lokasi", "kategori"):
                    d[f] = d.get(f) or h[f]
                d["waktu"] = d.get("waktu") or waktu(teks, kini)
        elif ulang_album:
            return simpan_sesi(chat, d)
    lanjut(chat, d, unit)

class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        rahasia = os.environ.get("WEBHOOK_SECRET")
        if not rahasia or self.headers.get("X-Telegram-Bot-Api-Secret-Token") != rahasia:
            self.send_response(403); self.end_headers(); return
        up = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        try:
            proses(up)
        except Exception as e:
            print("GAGAL:", repr(e))
            try:
                m = up.get("message") or up["callback_query"]["message"]
                kirim(m["chat"]["id"], "Maaf, terjadi gangguan. Coba lagi sebentar.")
            except Exception: pass
        self.send_response(200); self.end_headers()

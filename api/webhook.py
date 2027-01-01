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

def teks_aduan(i):
    x = q("select *, to_char(waktu_kejadian at time zone 'Asia/Jakarta','DD/MM/YYYY HH24.MI') w from laporan where id=%s", (i,))[0]
    unit = q("select no_lambung, jalur, perlu_cek from laporan_unit where laporan_id=%s order by id", (i,))
    baris = [f"Aduan #{i} dari {x['sumber']}",
             "Status: " + ("❌ DITOLAK" if x["verifikasi"] == "ditolak" else "✅ Masuk rekap")]
    if x["gabung_ke"]: baris.append(f"Digabung ke #{x['gabung_ke']}")
    baris += ["", f"Masalah: {x['kategori']}", f"Waktu: {x['w']} WIB", f"Lokasi: {x['lokasi'] or '-'}", "Unit:"]
    baris += [f"- {u['no_lambung']} (jalur {u['jalur'] or '-'})" + (" ⚠️ perlu dicek" if u["perlu_cek"] else "") for u in unit]
    baris += [f"Pelapor: {(x['pelapor'] or {}).get('nama') or 'anonim'}", f"Foto: {len(x['foto'])}", "",
              f"Keterangan: {(x['keterangan'] or '-')[:1500]}"]
    return "\n".join(baris)

def tombol_admin(i):
    return {"inline_keyboard": [[{"text": "✅ Terima", "callback_data": f"adm:1:{i}"},
                                 {"text": "❌ Tolak", "callback_data": f"adm:0:{i}"}]]}

def kabari_grup(i, dengan_foto=False):
    grup = os.environ.get("ADMIN_CHAT_ID")
    if not grup: return
    try:  # gagal memberi kabar tidak boleh menggagalkan aduan
        if dengan_foto:
            for f in q("select foto from laporan where id=%s", (i,))[0]["foto"]:
                tg("sendPhoto", chat_id=grup, photo=f, caption=f"Aduan #{i}")
        tg("sendMessage", chat_id=grup, text=teks_aduan(i), reply_markup=tombol_admin(i))
    except Exception as e:
        print("GAGAL kabar grup:", repr(e))

def statistik(arg):
    from rekap import rekap  # diimpor di sini agar tidak melingkar
    nama = {"hari": "Hari ini", "minggu": "Minggu ini", "bulan": "Bulan ini", "tahun": "Tahun ini"}
    if arg not in nama:
        baris = ["Statistik aduan (yang ditolak tidak dihitung)"]
        for j in nama:
            r = dict(rekap({"jenis": j}, False)["ringkas"])
            baris.append(f"{nama[j]}: {r['Laporan']} laporan, {r['Unit terdampak']} unit, {r['Kejadian unit']} kejadian")
        return "\n".join(baris + ["", "Rincian: /stats hari, minggu, bulan, atau tahun"])
    h = rekap({"jenis": arg}, False)
    jalur, unit = h["tabel"][0], h["tabel"][1]
    baris = [f"Rekap {h['periode']}"] + [f"{n}: {v}" for n, v in h["ringkas"]]
    if jalur["baris"]:
        baris += ["", "Per masalah (kejadian unit):"]
        baris += [f"- {k}: {sum(b[i] for b in jalur['baris'])}" for i, k in enumerate(jalur["kepala"][1:-1], 1)]
        baris += ["", "Per jalur:"] + [f"- {b[0]}: {b[-1]}" for b in jalur["baris"]]
        baris += ["", "Unit terbanyak:"] + [f"- {u} (jalur {j}): {n}" for u, j, n in unit["baris"][:5]]
    return "\n".join(baris)

def grup_admin(chat, msg, cb):
    teks = (msg.get("text") or "").split()
    perintah = teks[0].split("@")[0] if teks and not cb else ""
    if perintah == "/idgrup": return kirim(chat, f"ADMIN_CHAT_ID: {chat}")
    if str(chat) != os.environ.get("ADMIN_CHAT_ID"): return
    if perintah == "/stats": return kirim(chat, statistik(teks[1].lower() if len(teks) > 1 else ""))
    if not cb or not cb["data"].startswith("adm:"): return
    _, terima, i = cb["data"].split(":")
    status = "disetujui" if terima == "1" else "ditolak"
    nama = cb["from"].get("first_name", "admin")
    ubah = q("update laporan set verifikasi=%s where id=(select coalesce(gabung_ke,id) from laporan where id=%s) returning id", (status, int(i)))
    if not ubah: return tg("answerCallbackQuery", callback_query_id=cb["id"], text="Aduan tidak ditemukan")
    q("insert into riwayat(laporan_id,nama,aksi) values (%s,%s,%s)", (ubah[0]["id"], nama, f"telegram: {status}"))
    tg("answerCallbackQuery", callback_query_id=cb["id"], text=f"Aduan #{ubah[0]['id']} {status}")
    try:
        tg("editMessageText", chat_id=chat, message_id=msg["message_id"], reply_markup=tombol_admin(int(i)),
           text=teks_aduan(int(i)) + f"\n\nDiubah oleh {nama}")
    except urllib.error.HTTPError as e:
        print("Pesan tidak diubah:", e.code)

def proses(up):
    cb = up.get("callback_query")
    msg = cb["message"] if cb else up.get("message")
    if not msg: return
    if msg["chat"]["type"] != "private":
        return grup_admin(msg["chat"]["id"], msg, cb)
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
            kirim(chat, f"Aduan #{nomor} sudah masuk. Terima kasih.")
            return kabari_grup(nomor, dengan_foto=True)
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

import base64, hashlib, json, os, re, sys, urllib.request, uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler
sys.path.insert(0, os.path.dirname(__file__))
from _parser import KATEGORI, WIB
from webhook import q, http, simpan, ulang, kabari_grup

BATAS = 5  # kiriman per jam per alamat IP

class Salah(Exception): pass

def unggah(jpg, keterangan):
    batas = uuid.uuid4().hex
    isi = b"".join(f'--{batas}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                   for k, v in (("chat_id", os.environ["ADMIN_CHAT_ID"]), ("caption", keterangan)))
    isi += (f'--{batas}\r\nContent-Disposition: form-data; name="photo"; filename="aduan.jpg"\r\n'
            'Content-Type: image/jpeg\r\n\r\n').encode() + jpg + f"\r\n--{batas}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendPhoto",
                                 isi, {"Content-Type": f"multipart/form-data; boundary={batas}"})
    def kirim():
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)["result"]["photo"][-1]["file_id"]
    return ulang(kirim)

def terima(b, ip):
    cek = http("https://challenges.cloudflare.com/turnstile/v0/siteverify",
               {"secret": os.environ["TURNSTILE_SECRET"], "response": b.get("token", ""), "remoteip": ip})
    if not cek.get("success"): raise Salah("Verifikasi gagal. Muat ulang halaman lalu coba lagi.")
    unit = {u["no_lambung"]: u for u in q("select * from unit")}
    nomor = list(dict.fromkeys(str(n) for n in b.get("unit", [])))
    if not nomor or len(nomor) > 20 or any(n not in unit for n in nomor): raise Salah("Periksa nomor unit.")
    jalur = {u["jalur"] for u in unit.values() if u["jalur"]}
    pilihan = b.get("jalur", {})
    if any(not unit[n]["jalur"] and pilihan.get(n) not in jalur for n in nomor): raise Salah("Pilih jalur untuk unit cadangan.")
    if b.get("kategori") not in [k for k, _ in KATEGORI]: raise Salah("Pilih jenis masalah.")
    try: w = datetime.fromisoformat(b["waktu"]).replace(tzinfo=WIB)
    except (KeyError, ValueError, TypeError): raise Salah("Isi waktu kejadian.")
    if w > datetime.now(WIB) + timedelta(minutes=5): raise Salah("Waktu kejadian belum terjadi.")
    lokasi = str(b.get("lokasi", "")).strip()[:200]
    if not lokasi: raise Salah("Isi lokasi kejadian.")
    foto = b.get("foto", [])
    if not 1 <= len(foto) <= 3: raise Salah("Lampirkan 1 sampai 3 foto.")
    gambar = [base64.b64decode(f) for f in foto]
    if any(not g.startswith(b"\xff\xd8") or len(g) > 1_500_000 for g in gambar): raise Salah("Foto tidak bisa dipakai. Pilih foto lain.")
    h = hashlib.sha256((os.environ["TURNSTILE_SECRET"] + ip).encode()).hexdigest()
    q("delete from kiriman where waktu < now() - interval '1 hour'")
    if q("select count(*) n from kiriman where ip=%s", (h,))[0]["n"] >= BATAS:
        raise Salah("Terlalu banyak kiriman. Coba lagi dalam satu jam.")
    q("insert into kiriman(ip) values (%s)", (h,))
    d = {"waktu": w.isoformat(), "lokasi": lokasi, "kategori": b["kategori"], "unit": nomor, "jalur": None,
         "jalur_unit": pilihan, "ket": str(b.get("keterangan", ""))[:1000],
         "foto": [unggah(g, "Aduan web: " + ", ".join(nomor)) for g in gambar]}
    nama = str(b.get("nama", "")).strip()[:80]
    nomor_aduan = simpan(d, unit, {"nama": nama} if nama else None, "web")
    kabari_grup(nomor_aduan)  # foto sudah dikirim ke grup saat diunggah
    return nomor_aduan

class handler(BaseHTTPRequestHandler):
    def balas(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        self.balas(200, {"unit": {u["no_lambung"]: u["jalur"] for u in q("select * from unit")},
                         "kategori": [k for k, _ in KATEGORI], "sitekey": os.environ["TURNSTILE_SITE_KEY"]})

    def do_POST(self):
        try:
            n = int(self.headers["Content-Length"])
            if n > 4_400_000: raise Salah("Foto terlalu besar.")
            ip = self.headers.get("x-forwarded-for", "").split(",")[0].strip()
            self.balas(200, {"nomor": terima(json.loads(self.rfile.read(n)), ip)})
        except Salah as e:
            self.balas(400, {"pesan": str(e)})
        except Exception as e:
            print("GAGAL:", repr(e))
            self.balas(500, {"pesan": "Aduan belum terkirim karena gangguan server. Coba lagi."})

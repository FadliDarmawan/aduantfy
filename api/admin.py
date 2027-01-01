import base64, hashlib, hmac, json, os, sys, urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler
sys.path.insert(0, os.path.dirname(__file__))
from _parser import KATEGORI, WIB
from webhook import q, tg

VERIF = ("belum", "disetujui", "ditolak")
TINDAK = ("masuk", "diteruskan", "selesai")
HARI = "(l.waktu_kejadian at time zone 'Asia/Jakarta')::date"

def daftar(b):
    syarat, args = ["l.gabung_ke is null"], []
    for nama, sql in (("dari", HARI + " >= %s::date"), ("sampai", HARI + " <= %s::date"),
                      ("kategori", "l.kategori = %s"), ("verifikasi", "l.verifikasi = %s")):
        if b.get(nama): syarat.append(sql); args.append(b[nama])
    for nama, kolom in (("unit", "u.no_lambung"), ("jalur", "u.jalur")):
        if b.get(nama):
            syarat.append(f"exists(select 1 from laporan c join laporan_unit u on u.laporan_id=c.id "
                          f"where coalesce(c.gabung_ke,c.id)=l.id and {kolom}=%s)")
            args.append(b[nama].strip().upper())
    lap = q("select l.id, l.sumber, l.lokasi, l.kategori, l.keterangan, l.verifikasi, l.pelapor->>'nama' pelapor, "
            "cardinality(l.foto) n, to_char(l.waktu_kejadian at time zone 'Asia/Jakarta','YYYY-MM-DD\"T\"HH24:MI') waktu "
            f"from laporan l where {' and '.join(syarat)} order by l.waktu_kejadian desc limit 50", args)
    ids = [x["id"] for x in lap]
    anak = q("select id, gabung_ke, cardinality(foto) n, keterangan from laporan where gabung_ke = any(%s::bigint[]) order by id", (ids,))
    unit = q("select u.id, coalesce(l.gabung_ke,l.id) induk, u.no_lambung, u.jalur, u.tindak_lanjut, u.perlu_cek "
             "from laporan l join laporan_unit u on u.laporan_id=l.id where coalesce(l.gabung_ke,l.id) = any(%s::bigint[]) "
             "order by (l.gabung_ke is not null), u.id", (ids,))
    mirip = q(f"select l.id, min(b.id) ke from laporan l join laporan_unit x on x.laporan_id=l.id "
              "join laporan b on b.id<l.id and b.gabung_ke is null and b.verifikasi<>'ditolak' and b.kategori=l.kategori "
              f"and (b.waktu_kejadian at time zone 'Asia/Jakarta')::date={HARI} "
              "join laporan_unit y on y.laporan_id=b.id and y.no_lambung=x.no_lambung "
              "where l.id = any(%s::bigint[]) and l.verifikasi<>'ditolak' group by l.id", (ids,))
    mirip = {m["id"]: m["ke"] for m in mirip}
    for x in lap:
        punya = {}
        for u in unit:
            if u["induk"] == x["id"]: punya.setdefault(u["no_lambung"], u)
        x["unit"] = list(punya.values())
        x["gabungan"] = [a for a in anak if a["gabung_ke"] == x["id"]]
        x["mirip"] = mirip.get(x["id"])
    jalur = [r["jalur"] for r in q("select distinct jalur from unit where jalur is not null order by 1")]
    return {"laporan": lap, "kategori": [k for k, _ in KATEGORI], "jalur": jalur}

def aksi(b, nama):
    a, i = b["aksi"], int(b.get("id", 0))
    if a == "daftar": return daftar(b)
    if a == "foto":
        f = q("select foto[%s] f from laporan where id=%s", (int(b["ke"]) + 1, i))[0]["f"]
        jalur = tg("getFile", file_id=f)["result"]["file_path"]
        with urllib.request.urlopen(f"https://api.telegram.org/file/bot{os.environ['TELEGRAM_TOKEN']}/{jalur}", timeout=15) as r:
            return {"data": base64.b64encode(r.read()).decode()}
    if a == "ubah":
        if b["kategori"] not in [k for k, _ in KATEGORI] or b["verifikasi"] not in VERIF: raise ValueError("isian")
        w = datetime.fromisoformat(b["waktu"]).replace(tzinfo=WIB)
        q("update laporan set kategori=%s, waktu_kejadian=%s, lokasi=%s, verifikasi=%s where id=%s",
          (b["kategori"], w, b["lokasi"][:200], b["verifikasi"], i))
    elif a == "unit":
        if b["tindak"] not in TINDAK or not q("select 1 from unit where jalur=%s limit 1", (b["jalur"],)): raise ValueError("isian")
        no = q("select no_lambung n from laporan_unit where id=%s", (int(b["rid"]),))[0]["n"]
        # berlaku juga untuk unit yang sama di laporan gabungan
        q("update laporan_unit set jalur=%s, tindak_lanjut=%s where no_lambung=%s and laporan_id in "
          "(select id from laporan where id=%s or gabung_ke=%s)", (b["jalur"], b["tindak"], no, i, i))
    elif a == "gabung":
        ke = int(b["ke"])
        if ke == i or not q("select 1 from laporan where id=%s and gabung_ke is null", (ke,)): raise ValueError("induk")
        q("update laporan set gabung_ke=%s where id=%s or gabung_ke=%s", (ke, i, i))
    elif a == "lepas": q("update laporan set gabung_ke=null where id=%s", (i,))
    else: raise ValueError("aksi")
    catatan = {k: v for k, v in b.items() if k not in ("kunci", "nama", "id")}
    q("insert into riwayat(laporan_id,nama,aksi) values (%s,%s,%s)", (i, nama, json.dumps(catatan, ensure_ascii=False)))
    return {"ok": True}

def periksa(b, xff):
    sandi = os.environ["ADMIN_PASSWORD"]
    ip = "admin:" + hashlib.sha256((sandi + xff.split(",")[0]).encode()).hexdigest()
    if q("select count(*) n from kiriman where ip=%s and waktu > now() - interval '1 hour'", (ip,))[0]["n"] >= 10:
        return 429, "Terlalu banyak percobaan. Coba lagi dalam satu jam."
    if not hmac.compare_digest(str(b.get("kunci", "")).encode(), sandi.encode()):
        q("insert into kiriman(ip) values (%s)", (ip,))
        return 401, "Kata sandi salah."
    if not str(b.get("nama", "")).strip(): return 400, "Isi nama Anda."

class handler(BaseHTTPRequestHandler):
    def balas(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_POST(self):
        try:
            b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            tolak = periksa(b, self.headers.get("x-forwarded-for", ""))
            if tolak: return self.balas(tolak[0], {"pesan": tolak[1]})
            nama = str(b["nama"]).strip()[:60]
            self.balas(200, aksi(b, nama))
        except Exception as e:
            print("GAGAL:", repr(e))
            self.balas(500, {"pesan": "Permintaan gagal. Cek isian lalu coba lagi."})

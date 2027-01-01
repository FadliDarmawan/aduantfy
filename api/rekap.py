import json, os, sys
from collections import Counter
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qsl, urlparse
sys.path.insert(0, os.path.dirname(__file__))
from _parser import BULAN, KATEGORI, WIB
from webhook import q
from admin import periksa

HARI = "Senin Selasa Rabu Kamis Jumat Sabtu Minggu".split()
tgl = lambda d: f"{d.day} {BULAN[d.month-1].title()} {d.year}"

def rentang(b):
    jenis = b.get("jenis") or "bulan"
    d = date.fromisoformat(b.get("tanggal") or datetime.now(WIB).date().isoformat())
    if jenis == "hari": return d, d, f"{HARI[d.weekday()]}, {tgl(d)}"
    if jenis == "tahun": return date(d.year, 1, 1), date(d.year, 12, 31), f"Tahun {d.year}"
    awal = d.replace(day=1)
    akhir = (awal + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    if jenis == "bulan": return awal, akhir, f"{BULAN[d.month-1].title()} {d.year}"
    # minggu Senin-Minggu, dipotong di batas bulan
    senin = d - timedelta(days=d.weekday())
    a, z = max(senin, awal), min(senin + timedelta(days=6), akhir)
    ke = (d.day + awal.weekday() - 1) // 7 + 1
    return a, z, f"Minggu ke-{ke} {BULAN[d.month-1].title()} {d.year} ({a.day}-{z.day})"

def rekap(b, rinci):
    dari, sampai, label = rentang(b)
    rows = q("select r.*, m.lokasi, to_char(m.waktu_kejadian at time zone 'Asia/Jakarta','HH24.MI') jam "
             "from rekap r join laporan m on m.id=r.id where r.verifikasi<>'ditolak' and r.tanggal between %s and %s "
             "order by m.waktu_kejadian, r.id", (dari, sampai))
    if b.get("jalur"): rows = [r for r in rows if r["jalur"] == b["jalur"].strip().upper()]
    if b.get("unit"): rows = [r for r in rows if r["no_lambung"] == b["unit"].strip().upper()]
    laporan = {r["id"]: r for r in rows}
    kat = [k for k, _ in KATEGORI if any(r["kategori"] == k for r in rows)]
    tabel = []
    def tambah(judul, kepala, baris): tabel.append({"judul": judul, "kepala": kepala, "baris": baris})
    def silang(judul, nama, kunci, urut):
        isi = Counter((kunci(r), r["kategori"]) for r in rows)
        tambah(judul, [nama] + kat + ["Total"], [[x] + [isi[x, k] for k in kat] + [sum(isi[x, k] for k in kat)]
                                                  for x in urut({kunci(r) for r in rows})])
    angka = lambda s: (int("".join(c for c in s if c.isdigit()) or 0), s)
    silang("Kejadian per jalur dan masalah", "Jalur", lambda r: r["jalur"] or "-", lambda s: sorted(s, key=angka))
    unit = Counter((r["no_lambung"], r["jalur"] or "-") for r in rows)
    tambah("Unit paling sering diadukan", ["Unit", "Jalur", "Kejadian"], [[u, j, n] for (u, j), n in unit.most_common(15)])
    jenis = b.get("jenis") or "bulan"
    if jenis == "tahun":
        silang("Per bulan", "Bulan", lambda r: r["tanggal"].month, sorted)
        for baris in tabel[-1]["baris"]: baris[0] = BULAN[baris[0]-1].title()
    elif jenis != "hari":
        silang("Per hari", "Tanggal", lambda r: r["tanggal"], sorted)
        for baris in tabel[-1]["baris"]: baris[0] = f"{HARI[baris[0].weekday()][:3]} {baris[0].day}"
    status = Counter(r["tindak_lanjut"] for r in rows)
    tambah("Tindak lanjut", ["Status", "Unit-kejadian"], [[s, status[s]] for s in ("masuk", "diteruskan", "selesai")])
    hasil = {"periode": label, "tabel": tabel,
             "ringkas": [["Laporan", len(laporan)], ["Unit terdampak", len({r["no_lambung"] for r in rows})], ["Kejadian unit", len(rows)]]}
    if rinci:
        per = {}
        for r in rows: per.setdefault(r["id"], []).append(f"{r['no_lambung']} ({r['jalur'] or '-'})")
        tambah("Rincian aduan", ["No.", "Waktu", "Unit (jalur)", "Masalah", "Lokasi"],
               [[i, f"{r['tanggal']:%d/%m} {r['jam']}", ", ".join(per[i]), r["kategori"], r["lokasi"] or "-"] for i, r in laporan.items()])
        hasil["foto"] = q("select coalesce(gabung_ke,id) induk, id, cardinality(foto) n from laporan where coalesce(gabung_ke,id)=any(%s::bigint[]) order by 1,2", (list(laporan),))
    return hasil

def publik_aktif():
    return bool(q("select 1 from pengaturan where kunci='publik' and nilai='ya'"))

class handler(BaseHTTPRequestHandler):
    def balas(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(json.dumps(data, default=str).encode())

    def jalankan(self, fn):
        try: self.balas(*fn())
        except Exception as e:
            print("GAGAL:", repr(e))
            self.balas(500, {"pesan": "Rekap gagal dimuat. Cek isian lalu coba lagi."})

    def do_GET(self):
        def fn():
            if not publik_aktif(): return 403, {"pesan": "Dashboard publik sedang tidak dibuka."}
            return 200, rekap(dict(parse_qsl(urlparse(self.path).query)), False)
        self.jalankan(fn)

    def do_POST(self):
        def fn():
            b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            tolak = periksa(b, self.headers.get("x-forwarded-for", ""))
            if tolak: return tolak[0], {"pesan": tolak[1]}
            if "publik" in b:
                q("insert into pengaturan values ('publik',%s) on conflict (kunci) do update set nilai=excluded.nilai", ("ya" if b["publik"] else "tidak",))
                q("insert into riwayat(laporan_id,nama,aksi) values (0,%s,%s)", (str(b["nama"])[:60], f"dashboard publik: {bool(b['publik'])}"))
            return 200, {**rekap(b, True), "publik": publik_aktif()}
        self.jalankan(fn)

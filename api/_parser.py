import re
from datetime import datetime, timedelta, timezone
WIB = timezone(timedelta(hours=7))
KATEGORI = [("Telat berangkat", r"telat|terlambat|(tidak|tdk|gak|nggak|belum) (ber)?angkat"),
    ("Istirahat terlalu lama", r"istirahat|ngetem"), ("Mogok", r"mogok"),
    ("Mengisi BBM", r"\bbbm\b|\bsolar\b|isi bensin"), ("Pulang sebelum jadwal", r"\bpulang\b"),
    ("Perilaku kru", r"\bkru\b|sopir|supir|pramug|ugal|merokok"),
    ("Kondisi armada", r"\bac\b|bocor|rusak|kotor|\bpintu\b|\bban\b"), ("Lainnya", None)]
BULAN = "januari februari maret april mei juni juli agustus september oktober november desember".split()
JAM = r"(?:\b(?:jam|pukul|pkl)\s*(\d{1,2})(?:[.:](\d{2}))?|\b(\d{1,2})[.:](\d{2}))\b"
TGL = r"\b(\d{1,2})(?:[/-](\d{1,2})(?:[/-](\d{4}))?|\s+(" + "|".join(BULAN) + r")(?:\s+(\d{4}))?)\b"

def waktu(teks, kini):
    """ISO WIB bila jam disebut, selain itu None."""
    t = teks.lower()
    j = re.search(JAM, t)
    if not j: return None
    h, m = int(j[1] or j[3]), int(j[2] or j[4] or 0)
    d = kini - timedelta(days=1) if "kemarin" in t else kini
    g = re.search(TGL, t)
    try:
        if g:
            d = d.replace(day=int(g[1]), month=int(g[2]) if g[2] else BULAN.index(g[4]) + 1,
                          year=int(g[3] or g[5] or kini.year))
        w = d.replace(hour=h, minute=m, second=0, microsecond=0)
    except ValueError:
        return None
    if w > kini + timedelta(minutes=5) and not g and "kemarin" not in t: return None
    return w.isoformat()

def baca(teks, daftar):
    """daftar: himpunan nomor lambung yang sah."""
    t = teks.lower()
    unit, asing = [], []
    def tambah(n):
        k = str(int(n))
        tujuan = unit if k in daftar else asing
        if k not in tujuan: tujuan.append(k)
    for n in re.findall(r"\bl1[\s-]*0?([12])\b", t): unit.append(f"L1-0{n}")
    t = re.sub(r"\bl1[\s-]*0?[12]\b", " ", t)
    jalur = re.findall(r"\b(?:jalur|trayek|koridor)\s*(l1|\d{1,2}[ab]?)\b", t)
    t = re.sub(r"\b(?:jalur|trayek|koridor)\s*(l1|\d{1,2}[ab]?)\b", " ", t)
    for pola in (JAM, TGL, r"\b\d+\s*(menit|mnt|jam|hari|kali)\b", r"\b(tanggal|tgl)\s*\d+"):
        t = re.sub(pola, " ", t)
    awalan = r"\b(?:nomor|no\.?|unit|bus|armada|lambung)\s*(\d{1,3})\b"
    for n in re.findall(awalan, t): tambah(n)
    t = re.sub(awalan, " ", t)
    tempat = re.search(r"\b(?:di|dari)\s+([^,.\n]+)", t)
    if tempat: t = t[:tempat.start()] + " " + t[tempat.end():]
    for n in re.findall(r"\b\d{1,3}\b", t): tambah(n)
    kat = next((nama for nama, p in KATEGORI if p and re.search(p, teks.lower())), None)
    return {"unit": unit, "asing": asing, "jalur": jalur[0].upper() if jalur else None,
            "lokasi": tempat[1].strip() if tempat else None, "kategori": kat}

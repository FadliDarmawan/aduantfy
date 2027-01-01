create table if not exists riwayat(id bigint generated always as identity, laporan_id bigint not null, nama text not null, aksi text not null, waktu timestamptz default now());
-- laporan yang digabung dihitung satu kali per unit, memakai data laporan induk
drop view if exists rekap;
create view rekap as
select distinct on (m.id, u.no_lambung) m.id, u.no_lambung, u.jalur, m.kategori, m.verifikasi, u.tindak_lanjut, w::date tanggal,
  extract(isodow from w) hari,
  ceil((extract(day from w)+extract(isodow from date_trunc('month',w))-1)/7.0) minggu_ke,
  extract(month from w) bulan, extract(year from w) tahun
from laporan l join laporan m on m.id=coalesce(l.gabung_ke,l.id) join laporan_unit u on u.laporan_id=l.id
cross join lateral (select m.waktu_kejadian at time zone 'Asia/Jakarta' w) t
order by m.id, u.no_lambung, (l.gabung_ke is not null), u.id;

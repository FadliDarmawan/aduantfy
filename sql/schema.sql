create table unit(no_lambung text primary key, no_polisi text, operator text, jalur text, status text not null);
create table laporan(id bigint generated always as identity primary key, dibuat timestamptz default now(),
  sumber text not null, waktu_kejadian timestamptz not null, lokasi text, kategori text not null,
  keterangan text, foto text[] not null, pelapor jsonb,
  verifikasi text not null default 'belum', gabung_ke bigint references laporan(id));
create table laporan_unit(id bigint generated always as identity primary key,
  laporan_id bigint not null references laporan(id) on delete cascade,
  no_lambung text not null references unit, jalur text, tindak_lanjut text not null default 'masuk', perlu_cek boolean default false);
create table sesi(chat_id bigint primary key, draf jsonb not null);
create view rekap with (security_invoker=true) as
select l.id, u.no_lambung, u.jalur, l.kategori, l.verifikasi, u.tindak_lanjut, w::date tanggal,
  extract(isodow from w) hari,
  ceil((extract(day from w)+extract(isodow from date_trunc('month',w))-1)/7.0) minggu_ke,
  extract(month from w) bulan, extract(year from w) tahun
from laporan l join laporan_unit u on u.laporan_id=l.id
cross join lateral (select l.waktu_kejadian at time zone 'Asia/Jakarta' w) t
where l.gabung_ke is null;

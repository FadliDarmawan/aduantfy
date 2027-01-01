alter table laporan alter column verifikasi set default 'disetujui';
update laporan set verifikasi='disetujui' where verifikasi='belum';

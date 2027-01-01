# Bot Aduan Trans Jogja (tahap 1-2)
1. Neon: buat proyek, buka SQL Editor, jalankan `sql/schema.sql` lalu `sql/seed_unit.sql`.
2. Telegram: buat bot di @BotFather, simpan tokennya.
3. Unggah folder ini ke repo GitHub **privat**, lalu impor di Vercel.
4. Isi Environment Variables di Vercel: `TELEGRAM_TOKEN`, `DATABASE_URL` (connection string pooled dari Neon),
   `WEBHOOK_SECRET` (teks acak: huruf, angka, _ atau -). Lalu deploy ulang.
5. Di terminal sendiri:
   curl "https://api.telegram.org/bot<TOKEN>/setWebhook" -d url=https://<proyek>.vercel.app/api/webhook -d secret_token=<WEBHOOK_SECRET> -d max_connections=1

Foto disimpan sebagai file_id Telegram, jadi tidak memakai kuota penyimpanan.

## Tahap 3 (form web)
Lihat `sql/tahap3.sql`. Variabel baru: `ADMIN_CHAT_ID`, `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET`.

## Tahap 4 (admin di /admin/)
Jalankan `sql/tahap4.sql`, tambahkan variabel `ADMIN_PASSWORD`, lalu deploy.

## Tahap 5
Jalankan `sql/tahap4b.sql` dan `sql/tahap5.sql`. Laporan: /laporan/ , dashboard publik: /dashboard/

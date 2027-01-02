# Analisis HTTP AVISO

Tanggal: 26 Desember 2026. Ruang lingkup: autentikasi akun milik pengguna, pemeriksaan sesi, sumber informasi untuk `avs status`, dan dasar pemilihan teknologi. Dokumen ini tidak memuat nilai kredensial, kode verifikasi, cookie, token, atau identitas akun sebenarnya.

## Kesimpulan

Login dan pembacaan informasi akun telah berhasil diuji dengan HTTPS dari Python standard library. Pengujian memakai `AVISO_EMAIL` dan `AVISO_PASSWORD` dari environment, kemudian menyelesaikan verifikasi email yang diminta AVISO. Halaman akun memperlihatkan ID positif dan kontrol logout; cookie yang disimpan juga berhasil dipakai oleh proses baru.

Belum ditemukan endpoint JSON untuk profil lengkap dalam halaman dan script yang diperiksa. Empat field status tersedia pada HTML server: ID, nickname, status/rank, dan saldo utama. Satu request HTTPS dengan gzip menerima body 8.397 byte, menjadi 32.365 byte setelah dekompresi. Ini pengukuran satu respons, bukan batas ukuran atau benchmark umum. Client HTTP tidak perlu mengambil gambar, CSS, JavaScript, iklan, atau membuka WebSocket untuk membaca field tersebut.

Email pada halaman pengaturan ditampilkan melalui mekanisme tampilan email Cloudflare, bukan sebagai field plaintext yang ditemukan dalam pemeriksaan ini. Desain MVP menggunakan email yang dipakai saat login berhasil, diikat ke ID akun yang diverifikasi. Sumber ini harus dicatat sebagai `login`, bukan diklaim sebagai hasil endpoint profil. Jika sesi tidak memiliki metadata email yang terikat pada ID tersebut, tampilkan `-`.

## Observasi langsung

Label H01–H09 di bawah adalah nomor observasi penelitian ini, bukan ID Evidence dari REA. Browser/CDP tidak tersedia pada lingkungan pengujian; hasil fungsional berasal dari request HTTPS langsung dan inspeksi source JavaScript yang dirujuk situs.

| Observasi | Request atau sumber | Hasil yang diamati |
| --- | --- | --- |
| H01 | `GET /login` | HTML form `#login-form`, `method=POST`, tujuan pada `data-infa=/ajax/log_reg.php`. Field dasar: `func=login`, `username`, `password`. |
| H02 | `login.js`, `log_reg.js` | Browser menambahkan identifier dan metadata client. Form juga memiliki alur CAPTCHA bersyarat dan verifikasi tambahan. |
| H03 | `POST /ajax/log_reg.php`, hanya field dasar | HTTP 200 dengan body kosong; sesi akun belum aktif. HTTP 200 bukan bukti autentikasi berhasil. |
| H04 | Endpoint yang sama, dengan kelompok metadata client | Body dapat diparse sebagai JSON dengan key `status` dan `code`, meskipun Content-Type `text/html`. `status=true`, dengan instruksi `location.replace('2fa')`. Ini baru tahap verifikasi tambahan. |
| H05 | `GET /2fa` | Form `#two-fa-form`, tujuan `/ajax/log_reg.php`, field `func=2fa` dan `code`. Situs menyatakan perangkat baru memerlukan kode email. |
| H06 | `POST /ajax/log_reg.php`, `func=2fa` | `status=true`, instruksi redirect ke `/tasks`. Setelah redirect, halaman akun memuat ID positif dan kontrol logout. |
| H07 | `GET /settings` dari proses baru dengan cookie tersimpan | HTTP 200, `text/html`, 42.527 byte, ID akun positif. Penggunaan ulang cookie lintas proses berhasil. |
| H08 | `GET /settings`, `X-Requested-With: XMLHttpRequest`, `Accept: application/json` | Tetap `text/html`, 37.492 byte. Header ini tidak menghasilkan JSON profil. |
| H09 | `GET /`, sesi aktif, `Accept-Encoding: gzip` | HTTP 200, gzip, body jaringan 8.397 byte; empat field utama berhasil ditemukan dan saldo diparse sebagai Decimal setelah satuan dibuang. |

Perbedaan H03 dan H04 menunjukkan kelompok metadata memengaruhi alur login yang diuji. Pengujian ini belum mengisolasi field minimum yang diwajibkan server. Jangan menyimpulkan bahwa seluruh field selalu wajib, atau bahwa satu field tertentu sudah cukup. Login tambahan tidak diulang untuk menghindari pengiriman kode email berulang.

Metadata yang terlihat pada source form meliputi `murmur`, `murmur2`, `score`, `hashFont`, `userAgent`, `platform`, `screenRes`, `langs`, `gpu`, `os`, `osName`, `browser`, `timezone`, `memory`, dan `hardwareConcurrency`. Pada request penelitian, client dinyatakan sebagai client HTTP, informasi tampilan yang tidak tersedia dibiarkan kosong, dan identifier client baru digunakan. Ini bukan bukti bahwa semua kondisi pemeriksaan perangkat, CAPTCHA, atau kebijakan risiko akan menerima alur yang sama.

## Kontrak autentikasi yang dapat dipakai

```text
GET /login -> cookie awal + struktur form
POST /ajax/log_reg.php (func=login + kredensial + descriptor client)
  -> ditolak / respons tidak dikenal
  -> CAPTCHA bila diminta
  -> pending verification: redirect ke /2fa
       GET /2fa
       POST /ajax/log_reg.php (func=2fa + code), cookie pending yang sama
  -> redirect tujuan yang dikenal
GET halaman akun -> verifikasi identitas akun dan elemen status
Simpan sesi aktif setelah verifikasi akhir berhasil
```

Field `code` merupakan JavaScript untuk antarmuka situs, bukan data profil. Client harus mengenali hanya tindakan yang dibutuhkan, seperti redirect literal menuju path yang telah diizinkan. Jangan menjalankan `eval`, `exec`, atau JavaScript balasan. Pesan tampilan tidak menentukan keberhasilan login. URL redirect harus tetap HTTPS pada origin AVISO yang diizinkan.

Kode verifikasi hanya dipakai dalam memori. Jika CAPTCHA atau metode verifikasi yang belum didukung muncul, laporkan keadaan tersebut dan hentikan alur otomatis. Jangan menganggap respons kosong, halaman publik dengan HTTP 200, atau `status=true` sebelum verifikasi akhir sebagai sesi aktif.

## Sumber setiap field status

| Field CLI | Sumber yang diamati | Aturan pembacaan |
| --- | --- | --- |
| `ID` | `#user-block-info-userid` | Bilangan bulat positif; cocokkan dengan identitas sesi bila metadata sudah ada. |
| `Ник` | `#user-block-info-username` | Teks nickname; tidak diturunkan dari alamat email. |
| `Статус` | `.user-block-info__item` berlabel `Статус:`, dengan `.info_value a[href="/rating"]` | Label dan value dapat bersarang; jangan bergantung pada nomor baris atau urutan anak yang kaku. |
| `Balance` | `#new-money-ballans` | Saldo utama; teks memiliki akhiran `руб.`. Normalisasi satuan/pemisah lalu gunakan Decimal. |
| Saldo iklan, di luar output MVP | `#new-money-rekl` | Terpisah dari saldo utama; tidak boleh menggantikan `Balance`. |
| `Email` | Input email pada login yang berhasil, terikat ke ID hasil verifikasi | Simpan provenance `login`; email server yang ditampilkan pada settings belum diperoleh sebagai plaintext dalam analisis ini. |
| `Dir` | Resolver direktori lokal | Lokasi aktual data akun, biasanya `$HOME/.aviso`. |
| `Binary` | Resolver executable lokal | Binary yang sedang digunakan, atau lokasi instalasi yang telah divalidasi. |

Pemeriksaan sesi menggunakan bukti positif identitas akun. Cookie yang ada di disk saja tidak membuktikan sesi masih aktif. Halaman login atau `/2fa` menunjukkan autentikasi belum lengkap; hilangnya selector pada halaman lain harus dibedakan dari sesi kedaluwarsa karena dapat berarti perubahan markup.

## Batas pencarian endpoint

Pemeriksaan mencakup halaman login, verifikasi email, halaman akun, pengaturan, request pengaturan dengan header AJAX/JSON, serta script `login.js`, `log_reg.js`, `site_main.js`, `startbd_utils.js`, `device_check.js`, dan `settings.js` yang dirujuk situs.

`site_main.js` memperlihatkan navigasi AJAX yang mengambil dan membaca layout HTML. `settings.js` menunjuk operasi perubahan pengaturan; tidak ditemukan metode baca profil lengkap dalam bagian yang diperiksa. Operasi perubahan akun, pembayaran, penarikan, pengambilan hadiah, dan penyelesaian tugas tidak dijalankan.

Halaman [API resmi AVISO](https://aviso.bz/request-api) menyatakan akses dan dokumentasi API diberikan setelah permintaan disetujui, dengan fungsi yang dijelaskan untuk pengelolaan kampanye iklan dan tugas. Halaman tersebut tidak membuktikan tersedianya endpoint publik untuk profil pekerja atau pelaksanaan semua jenis tugas. Tidak ada permintaan akses API yang dikirim atas nama pengguna.

Kesimpulan pencarian dibatasi pada sumber di atas: endpoint profil JSON belum ditemukan, bukan dinyatakan tidak ada di seluruh layanan.

## Hal yang belum terverifikasi

- Field minimum descriptor client dan perilaku perangkat yang sama pada login berikutnya.
- Masa berlaku sesi serta semua cabang kredensial salah, CAPTCHA, rate limit, atau kode email kedaluwarsa.
- Sumber email profil berbentuk plaintext/JSON yang terpisah dari input login.
- Endpoint dan persyaratan tiap jenis tugas; membutuhkan analisis tersendiri sebelum fitur runner dirancang.
- Ukuran binary, konsumsi RAM, waktu startup, dan kompatibilitas lintas distro; belum ada build aplikasi.

Source pendukung: [form login AVISO](https://aviso.bz/login), [script autentikasi](https://aviso.bz/statica/js/log_reg.js?v=1237), [script navigasi](https://aviso.bz/statica/js/site_main.js?v=1237.1797939391), dan [halaman API](https://aviso.bz/request-api). Nilai live akun tidak disertakan dalam dokumen atau repository.

Snapshot HTML/JSON mentah penelitian telah dibersihkan setelah pemetaan sumber field. Cookie sesi untuk kelanjutan kerja dipertahankan sementara pada `/tmp/avs-aviso-research-20261226/session.cookies` dengan izin `0600`, di dalam direktori `0700`, terpisah dari repository. Password dan kode verifikasi tidak disimpan di sana. Pada akhir fase analisis ini, aplikasi dan direktori runtime `$HOME/.aviso` belum dibuat; status implementasi selanjutnya ada pada checkpoint.

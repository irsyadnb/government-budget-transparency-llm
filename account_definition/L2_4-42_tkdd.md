---
level: 2
kategori_utama: "Pendapatan"
hierarki:
  l1_kode: "4"
  l1_nama: "Pendapatan"
  l2_kode: null
  l2_nama: null
  l3_kode: null
  l3_nama: null
nilai_di_basis_data: "42. TKDD"
kode_unik: "4.42"
status_definisi: "eksplisit"
alias:
  - pendapatan transfer
  - TKD
kualitas_data:
  kelengkapan_sumber: "tinggi"
  konsistensi: "tinggi"
---

## 1) Ringkasan 3 kalimat (maks)

TKDD mencakup seluruh pendapatan transfer ke daerah: (i) Transfer Pemerintah Pusat/“TKD” dari APBN (DBH, DAU, DAK, Dana Otonomi Khusus, Dana Keistimewaan, dan Dana Insentif Fiskal), serta (ii) Transfer antar-daerah (bagi hasil antardaerah dan bantuan keuangan). Pada level L3, kelompok ini dipecah minimal menjadi 421 (Transfer Pemerintah Pusat) dan 422 (Transfer Antar Daerah). Untuk pemetaan kueri, istilah seperti “DAU/DAK/DBH/CHT/Otsus/Keistimewaan/Insentif Fiskal” diarahkan ke 421, sedangkan “bagi hasil provinsi ke kab/kota” atau “bantuan keuangan provinsi/kab/kota” diarahkan ke 422.

## 2) Daftar Sumber (beri ID)

- [S1] PP_12_2019 (Pengelolaan Keuangan Daerah)
- [S2] PERMENDAGRI_15_2024 (Pedoman Penyusunan APBD)
- [S3] UU_1_2022 (HKPD)

## 3) Kutipan Verbatim per Sumber

**[S1] PP_12_2019 — Pasal 34 ayat (1)**

> Pendapatan transfer sebagaimana dimaksud dalam Pasal 30 huruf b meliputi:  
> a. transfer Pemerintah Pusat; dan  
> b. transfer antar-daerah

**[S2] PERMENDAGRI_15_2024 — hal. 35**

> Pendapatan transfer merupakan dana yang bersumber dari pemerintah pusat dan pemerintah daerah lainnya.

**[S3] UU_1_2022 — Pasal 1 (Definisi)**

> Transfer ke Daerah yang selanjutnya disingkat TKD adalah dana yang bersumber dari APBN dan merupakan bagian dari belanja negara yang dialokasikan dan disalurkan kepada Daerah untuk dikelola oleh Daerah dalam rangka mendanai penyelenggaraan Urusan Pemerintahan yang menjadi kewenangan Daerah.

## 4) Ringkasan Terkait (bukan definisi langsung)

TKD (APBN→Daerah) pada praktiknya mencakup DBH (termasuk DBH CHT/SDA), DAU (bagian bebas dan bagian ditentukan penggunaannya), DAK (Fisik/Non-Fisik), Dana Otsus, Dana Keistimewaan, serta Dana Insentif Fiskal; “Dana Desa” adalah **pendapatan desa (APBDes)**, bukan pendapatan APBD provinsi/kab/kota. Transfer antar-daerah meliputi Bagi Hasil antardaerah (mis. PBBKB/PAP/Pajak Rokok bagian kab/kota) dan Bantuan Keuangan antar-daerah; keduanya dicatat di 422, bukan 421. Istilah lama “Dana Perimbangan” dinonaktifkan dalam klasifikasi terbaru; gunakan butir aktif (DBH/DAU/DAK, Otsus/Keistimewaan, Insentif Fiskal) untuk konsistensi kode dan query.

## 5) Ketentuan & Pengecualian (jika ada)

- Bukan TKDD: PAD (41x) dan Hibah (431) — hibah dari pusat/daerah lain tetap diklasifikasikan sebagai 431, bukan TKDD.
- Pemetaan kueri: “DBH, DAU, DAK, Otsus, Keistimewaan, Insentif Fiskal” → 421; “bagi hasil provinsi ke kab/kota, bantuan keuangan provinsi/kab/kota” → 422.
- Dana Desa adalah pendapatan desa (APBDes), sehingga **jangan** dimasukkan ke agregat pendapatan APBD provinsi/kab/kota dalam penyusunan SQL.
- Perubahan nomenklatur: hindari kode dinonaktifkan (mis. “Dana Perimbangan”); gunakan nomenklatur aktif Permendagri 15/2024 untuk tahun berjalan agar hasil agregasi dan viz konsisten lintas daerah/TA.

-----
Akun: 42. TKDD (Kategori: Pendapatan)

Definisi:
TKDD mencakup seluruh pendapatan transfer ke daerah: (i) Transfer Pemerintah Pusat/“TKD” dari APBN (DBH, DAU, DAK, Dana Otonomi Khusus, Dana Keistimewaan, dan Dana Insentif Fiskal), serta (ii) Transfer antar-daerah (bagi hasil antardaerah dan bantuan keuangan). Pada level L3, kelompok ini dipecah minimal menjadi 421 (Transfer Pemerintah Pusat) dan 422 (Transfer Antar Daerah). Untuk pemetaan kueri, istilah seperti “DAU/DAK/DBH/CHT/Otsus/Keistimewaan/Insentif Fiskal” diarahkan ke 421, sedangkan “bagi hasil provinsi ke kab/kota” atau “bantuan keuangan provinsi/kab/kota” diarahkan ke 422.

Istilah Terkait & Pertanyaan Pengguna:
Apa itu TKDD?
Apa itu TKD?
Pendapatan Transfer
Transfer ke Daerah
Dana dari APBN
Transfer Pemerintah Pusat (421)
Transfer Antar Daerah (422)
DBH (Dana Bagi Hasil)
DAU (Dana Alokasi Umum)
DAK (Dana Alokasi Khusus)
DAK Fisik
DAK Non-Fisik
Dana Otonomi Khusus (Otsus)
Dana Keistimewaan
Dana Insentif Fiskal (DIF)
DBH CHT (Cukai Hasil Tembakau)
DBH SDA (Sumber Daya Alam)
Bagi hasil antardaerah
Bantuan keuangan antardaerah
Bagi hasil provinsi ke kab/kota
Bantuan keuangan provinsi/kab/kota
Perbedaan PAD dan Pendapatan Transfer
Apakah hibah termasuk TKDD?
Apakah Dana Desa termasuk TKDD?
Dana Desa adalah pendapatan APBDes
Dana Perimbangan (nomenklatur lama/dinonaktifkan)
PP 12 2019 Pasal 34
UU 1 2022 TKD
Permendagri 15 2024 Pendapatan Transfer
-----

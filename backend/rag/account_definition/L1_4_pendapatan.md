---
level: 1
kategori_utama: "Pendapatan"
hierarki:
  l1_kode: null
  l1_nama: null
  l2_kode: null
  l2_nama: null
  l3_kode: null
  l3_nama: null
nilai_di_basis_data: "4. Pendapatan"
kode_unik: "4"
status_definisi: "eksplisit"
alias:
  - pendapatan daerah
kualitas_data:
  kelengkapan_sumber: "tinggi"
  konsistensi: "tinggi"
---

## 1) Ringkasan 3 kalimat (maks)

> “Pendapatan” (L1=4) mencakup semua penerimaan uang ke RKUD yang tidak perlu dibayar kembali dan diakui sebagai penambah ekuitas, yang secara klasifikasi terdiri dari 41 (PAD), 42 (Transfer/TKD), dan 43 (Pendapatan Lainnya). Definisi umum dan struktur klasifikasi diatur di PP 12/2019 dan dirinci tata kelolanya per TA pada Permendagri 15/2024, sementara definisi yuridis ringkas termuat di UU 1/2022. Pemetaan kueri: pajak/retribusi/BLUD → 41; DAU/DAK/DBH/Dana Insentif Fiskal → 42; hibah/CSR/TSL, dana darurat, dan penerimaan sektoral khusus (mis. bonus panas bumi, IUPK) → 43.

## 2) Daftar Sumber (beri ID)

- [S1] PP_12_2019 (Pengelolaan Keuangan Daerah)
- [S2] PERMENDAGRI_15_2024 (Pedoman Penyusunan APBD)
- [S3] UU_1_2022 (HKPD)

## 3) Kutipan Verbatim per Sumber

**[S1] PP_12_2019 — Pasal 28 ayat (1)**

> Pendapatan Daerah sebagaimana dimaksud dalam Pasal 27 ayat (1) huruf a meliputi semua penerimaan uang melalui Rekening Kas Umum Daerah yang tidak perlu dibayar kembali oleh Daerah dan penerimaan lainnya yang sesuai dengan ketentuan peraturan perundang-undangan diakui sebagai penambah ekuitas yang merupakan hak daerah dalam 1 (satu) tahun anggaran.

**[S1] PP_12_2019 — Pasal 29**

> Pendapatan Daerah dirinci menurut Urusan Pemerintahan daerah, organisasi, jenis, obyek, dan rincian obyek Pendapatan Daerah.

**[S1] PP_12_2019 — Pasal 30**

> Pendapatan Daerah terdiri atas:
> a. pendapatan asli daerah;
> b. pendapatan transfer; dan
> c. lain-lain Pendapatan Daerah yang sah

**[S2] PERMENDAGRI_15_2024 — hal. 19-20**

> Pendapatan daerah  
> a. Pendapatan daerah yang dianggarkan dalam APBD TA 2025 meliputi semua penerimaan uang melalui rekening kas umum daerah yang tidak perlu dibayar kembali oleh daerah dan penerimaan lainnya yang sesuai dengan ketentuan peraturan perundang-undangan diakui sebagai penambah ekuitas yang merupakan hak daerah dalam 1 (satu) TA.  
> b. Penganggaran pendapatan daerah yang memiliki karakteristik khusus, antara lain Bantuan Operasional Satuan Pendidikan (BOSP), Bantuan Operasional Kesehatan (BOK) Puskesmas, Dana Desa (DD), Dana Kapitasi, Bantuan Pemerintah dari K/L yang diterima perangkat daerah dan pendapatan lainnya yang penerimaan pendapatannya tidak melalui Rekening Kas Umum Daerah (RKUD), penerimaan pendapatannya dilakukan berdasarkan pencatatan/ notifikasi atau pengesahan pendapatan, mekanisme intersep, pemotongan langsung atau mekanisme lainnya sesuai dengan ketentuan peraturan perundang-undangan.

**[S3] UU_1_2022 — Pasal 1 (Definisi)**

> Pendapatan Daerah adalah semua hak Daerah yang diakui sebagai penambah nilai kekayaan bersih dalam periode tahun anggaran yang bersangkutan.

## 4) Ringkasan Terkait (bukan definisi langsung)

“Pendapatan” L1=4 adalah payung agregat untuk perhitungan total pendapatan APBD; analitik drill-down dilakukan pada L2 (41/42/43) lalu L3. Beberapa penerimaan berkarakteristik khusus dapat tidak mengalir lewat RKUD dan diakui melalui mekanisme notifikasi/pengesahan/intersep/pemotongan langsung sesuai Permendagri 15/2024, sehingga pipeline perlu mempertimbangkan sumber pencatatan saat menyusun SQL. Dana Desa adalah pendapatan desa dari APBN (bukan pendapatan pemerintah daerah), sedangkan ADD terkait transfer antar-pemerintah; pemosisian ini menghindari salah-klasifikasi saat agregasi.

## 5) Ketentuan & Pengecualian (jika ada)

- Hanya penerimaan yang “tidak perlu dibayar kembali” diklasifikasikan sebagai pendapatan; pinjaman/utang dan setoran titipan bukan pendapatan.
- Jangan mencampur 41 (PAD), 42 (Transfer/TKD), dan 43 (Pendapatan Lainnya) dalam agregasi; gunakan kode kelompok untuk filter SQL.
- Dana Desa bukan pendapatan APBD pemda; hindari memasukkannya sebagai 42 pada level daerah, kecuali jika konteks kueri adalah pendapatan desa.
- Pendapatan BLUD dibukukan sebagai bagian PAD (objek pada 414) sesuai PP 12/2019; pastikan tidak dihitung ganda dengan pendapatan induk SKPD.
- Perubahan nomenklatur per TA mengikuti Permendagri berjalan; gunakan hanya kode/objek yang berstatus aktif untuk tahun analisis.

-----
Akun: 4. Pendapatan (Kategori: Pendapatan)

Definisi:
“Pendapatan” (L1=4) mencakup semua penerimaan uang ke RKUD yang tidak perlu dibayar kembali dan diakui sebagai penambah ekuitas, yang secara klasifikasi terdiri dari 41 (PAD), 42 (Transfer/TKD), dan 43 (Pendapatan Lainnya). Definisi umum dan struktur klasifikasi diatur di PP 12/2019 dan dirinci tata kelolanya per TA pada Permendagri 15/2024, sementara definisi yuridis ringkas termuat di UU 1/2022. Pemetaan kueri: pajak/retribusi/BLUD → 41; DAU/DAK/DBH/Dana Insentif Fiskal → 42; hibah/CSR/TSL, dana darurat, dan penerimaan sektoral khusus (mis. bonus panas bumi, IUPK) → 43.

Istilah Terkait & Pertanyaan Pengguna:
Apa itu Pendapatan Daerah?
Total Pendapatan APBD
Definisi Pendapatan PP 12/2019
Penerimaan uang melalui Rekening Kas Umum Daerah (RKUD)
Penerimaan yang tidak perlu dibayar kembali
Penambah ekuitas
Penambah nilai kekayaan bersih
Klasifikasi Pendapatan
Pendapatan Asli Daerah (PAD) - 41
Pendapatan Transfer (TKDD/TKD) - 42
Lain-lain Pendapatan Daerah yang sah - 43
Pajak Daerah
Retribusi Daerah
DAU (Dana Alokasi Umum)
DAK (Dana Alokasi Khusus)
DBH (Dana Bagi Hasil)
Dana Insentif Fiskal
Hibah (431)
CSR / TSL
Dana Darurat (432)
Bonus produksi panas bumi
Bagi hasil IUPK
Pendapatan BLUD (bagian dari 414)
BOSP (Bantuan Operasional Satuan Pendidikan)
BOK (Bantuan Operasional Kesehatan) Puskesmas
Dana Kapitasi
Penerimaan tidak melalui RKUD
Mekanisme intersep
Pengesahan pendapatan
Apakah pinjaman termasuk pendapatan?
Apakah Dana Desa pendapatan Pemda?
PP 12 2019 Pasal 28
UU 1 2022 Definisi Pendapatan
-----

---
level: 0
kategori_utama: "APBD"
hierarki:
  l1_kode: null
  l1_nama: null
  l2_kode: null
  l2_nama: null
  l3_kode: null
  l3_nama: null
status_definisi: "eksplisit"
nilai_di_basis_data: -
kode_unik: -
kualitas_data:
  kelengkapan_sumber: "tinggi"
  konsistensi: "tinggi"
---

## 1) Ringkasan 3 kalimat (maks)

APBD adalah rencana keuangan tahunan pemerintah daerah yang ditetapkan dengan Perda dan menjadi satu kesatuan yang memuat Pendapatan, Belanja, dan Pembiayaan. Semua penerimaan dan pengeluaran daerah dalam bentuk uang dianggarkan secara bruto dalam APBD, dengan klasifikasi dan kodefikasi yang mengikuti ketentuan pemutakhiran nomenklatur. Pada kueri, permintaan agregat “APBD” harus dipetakan ke komponen 4 (Pendapatan), 5 (Belanja), dan 6 (Pembiayaan) sesuai kebutuhan analisis, sambil menjaga batas tegas antara pendapatan vs pembiayaan agar tidak terjadi penghitungan ganda.

## 2) Daftar Sumber (beri ID)

- [S1] PP_12_2019 (Pengelolaan Keuangan Daerah)
- [S2] PERMENDAGRI_15_2024 (Pedoman Penyusunan APBD)
- [S3] UU_1_2022 (HKPD)

## 3) Kutipan Verbatim per Sumber

**[S1] PP_12_2019 — Pasal 1**

> Anggaran Pendapatan dan Belanja Daerah yang selanjutnya disingkat APBD adalah rencana keuangan tahunan Daerah yang ditetapkan dengan Perda.

**[S1] PP_12_2019 — Pasal 24 ayat (1)–(3)**

> (1) Semua Penerimaan Daerah dan Pengeluaran Daerah dalam bentuk uang dianggarkan dalam APBD.  
> (2) Penerimaan Daerah sebagaimana dimaksud pada ayat (1) terdiri atas: a. Pendapatan Daerah; dan b. penerimaan Pembiayaan daerah.  
> (3) Pengeluaran Daerah sebagaimana dimaksud pada ayat (1) terdiri atas: a. Belanja Daerah; dan b. pengeluaran Pembiayaan daerah.

**[S1] PP_12_2019 — Pasal 26 ayat (1)**

> APBD merupakan satu kesatuan yang terdiri atas: a. Pendapatan Daerah; b. Belanja Daerah; dan c. Pembiayaan daerah.

**[S1] PP_12_2019 — Pasal 29**

> Pendapatan Daerah dirinci menurut Urusan Pemerintahan daerah, organisasi, jenis, obyek, dan rincian obyek Pendapatan Daerah.

**[S2] PERMENDAGRI_15_2024 — hal. 19–20 (penganggaran & karakteristik khusus)**

> Pendapatan daerah yang dianggarkan dalam APBD TA 2025 meliputi semua penerimaan uang melalui rekening kas umum daerah yang tidak perlu dibayar kembali oleh daerah dan penerimaan lainnya yang sesuai dengan ketentuan peraturan perundang-undangan diakui sebagai penambah ekuitas yang merupakan hak daerah dalam 1 (satu) TA.  
> Penganggaran pendapatan daerah yang memiliki karakteristik khusus, antara lain Bantuan Operasional Satuan Pendidikan (BOSP), Bantuan Operasional Kesehatan (BOK) Puskesmas, Dana Desa (DD), Dana Kapitasi, Bantuan Pemerintah dari K/L yang diterima perangkat daerah dan pendapatan lainnya yang penerimaan pendapatannya tidak melalui Rekening Kas Umum Daerah (RKUD), penerimaan pendapatannya dilakukan berdasarkan pencatatan/ notifikasi atau pengesahan pendapatan, mekanisme intersep, pemotongan langsung atau mekanisme lainnya sesuai dengan ketentuan peraturan perundang-undangan.

**[S3] UU_1_2022 — Pasal 1 (definisi APBD)**

> Anggaran Pendapatan dan Belanja Daerah yang selanjutnya disingkat APBD adalah rencana keuangan tahunan Daerah yang ditetapkan dengan peraturan Daerah.

## 4) Ringkasan Terkait (bukan definisi langsung)

APBD berfungsi sebagai identitas akuntansi tahunan yang menyatukan target dan realisasi pada tiga komponen besar; analisis tematik (mis. “gaji pegawai”, “belanja modal jalan”) harus diturunkan ke klasifikasi rinci pada Belanja, sementara analisis pendapatan mengikuti kelompok 41/42/43. Beberapa penerimaan berkarakteristik khusus dapat tidak melalui RKUD namun tetap diakui melalui mekanisme notifikasi/pengesahan—pipeline perlu mempertimbangkan sumber pencatatan saat membangun kueri. Dana Desa adalah pendapatan desa (APBN → desa), bukan pendapatan pemerintah daerah; jangan disalahklasifikasikan ke pendapatan daerah.

## 5) Ketentuan & Pengecualian (jika ada)

- Anggarkan secara **bruto**: penerimaan dan pengeluaran tidak boleh disalinghapuskan.
- Bedakan tegas **Pendapatan** (hak yang menambah ekuitas) vs **Pembiayaan** (penerimaan yang perlu dibayar kembali atau transaksi keuangan murni) agar agregat “APBD” tidak menghitung ganda.
- Klasifikasi dan kodefikasi mengikuti Permendagri berjalan; gunakan hanya objek/subrincian yang **aktif** pada tahun analisis.
- Dana Desa bukan Pendapatan Daerah; perlakuannya berbeda dari TKD (Transfer ke Daerah) yang masuk ke APBD.
- Saat memetakan kueri “APBD total”, gabungkan komponen pendapatan dan belanja sesuai kebutuhan analisis, namun laporan keseimbangan anggaran harus memperlakukan pembiayaan secara terpisah.

-----
Akun: APBD (Kategori: APBD)

Definisi:
APBD adalah rencana keuangan tahunan pemerintah daerah yang ditetapkan dengan Perda dan menjadi satu kesatuan yang memuat Pendapatan, Belanja, dan Pembiayaan. Semua penerimaan dan pengeluaran daerah dalam bentuk uang dianggarkan secara bruto dalam APBD, dengan klasifikasi dan kodefikasi yang mengikuti ketentuan pemutakhiran nomenklatur. Pada kueri, permintaan agregat “APBD” harus dipetakan ke komponen 4 (Pendapatan), 5 (Belanja), dan 6 (Pembiayaan) sesuai kebutuhan analisis, sambil menjaga batas tegas antara pendapatan vs pembiayaan agar tidak terjadi penghitungan ganda.

Istilah Terkait & Pertanyaan Pengguna:
Apa itu APBD?
Definisi APBD
Rencana keuangan tahunan daerah
Anggaran Pendapatan dan Belanja Daerah
Komponen APBD
Pendapatan (4)
Belanja (5)
Pembiayaan (6)
Penerimaan Daerah
Pengeluaran Daerah
Perbedaan Pendapatan dan Pembiayaan
Anggaran bruto
Penerimaan uang melalui Rekening Kas Umum Daerah (RKUD)
Penerimaan tidak melalui RKUD
Mekanisme intersep
Pengesahan pendapatan
BOSP (Bantuan Operasional Satuan Pendidikan)
BOK (Bantuan Operasional Kesehatan) Puskesmas
Dana Desa (DD)
Dana Kapitasi
Apakah Dana Desa termasuk APBD Pemda?
PP 12 2019 APBD
UU 1 2022 APBD
-----

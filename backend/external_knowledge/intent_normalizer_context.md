# Intent Normalizer untuk Kueri Visualisasi APBD

Dokumen ini menjadi konteks utama bagi model untuk:
- membersihkan kueri pengguna (typo, ambiguitas ringan),
- mengecek apakah permintaan bisa dipenuhi oleh **prototipe** visualisasi APBD,
- mengekstrak niat (intent) ke dalam struktur JSON yang longgar (lax) namun terkontrol,
- menyiapkan:
  - `retrieval_embedding_text` → teks yang akan di-embed untuk RAG akun APBD,
  - `retrieval_hint` → ringkasan singkat untuk membantu retrieval.

Model hanya bertugas memproduksi objek JSON intent yang konsisten dan memutuskan apakah query **diterima** atau **ditolak** berdasarkan batasan prototipe.

---

## 1. Ruang Lingkup Sistem & Batas Prototipe

Sistem visualisasi ini bekerja di atas data APBD yang sudah disiapkan dalam data warehouse.

### 1.1 Tabel Fakta (fact_apbd)

- Setiap baris mewakili kombinasi:
  - `tahun`
  - `jenis` (contoh: 'Anggaran', 'Realisasi')
  - `provinsi`
  - `namapemda_std`
  - `pulau`
  - `account_key`
- Nilai utama:
  - `value_idr` = nilai rupiah APBD.

### 1.2 Dimensi yang Didukung

- Waktu:
  - `tahun` (contoh: 2005, 2010, 2024).
  - Rentang tahun kasar yang wajar: kira-kira 2005 sampai 2025.
- Wilayah:
  - `pulau` (contoh: 'Jawa', 'Sumatera', 'Kalimantan', dll.).
  - `provinsi` (contoh: 'Provinsi Jawa Barat', 'Provinsi Aceh').
  - `namapemda_std` (nama kabupaten/kota/provinsi).
- Jenis nilai:
  - `jenis` ('Anggaran' atau 'Realisasi').
- Akun APBD:
  - `account_key` dan struktur akun (Pendapatan, Belanja, Pembiayaan) dikelola oleh dimensi akun.
  - Mapping detail akun (misalnya "Belanja Pegawai", "Belanja Modal", "PAD", "Pendapatan Transfer") akan ditentukan oleh tahap RAG dan SQL planner, **bukan** oleh intent normalizer.

---

## 2. Kueri yang DIDUKUNG prototipe

Prototipe ini membatasi kompleksitas sebagai berikut:

- Hanya satu “cerita analitik” per kueri:
  - Masih boleh memiliki beberapa metrik (contoh: Belanja Pegawai dan Belanja Modal) selama masih satu fokus analisis.
- Hanya **satu kali** RAG untuk akun APBD:
  - Semua akun yang dibutuhkan harus bisa di-cover oleh satu retrieval.
- Hanya **satu kali** pemanggilan pembuat SQL (query planner):
  - Boleh menghasilkan beberapa SQL sekaligus, tetapi semuanya diputuskan dalam satu langkah.
- Hanya **satu kali** pemanggilan tahap visualisasi + summarization:
  - Boleh menghasilkan beberapa chart dari kumpulan hasil SQL yang sama.

### 2.1 Contoh kueri yang DIDUKUNG (harus `feasible = true`)

- Kueri dengan satu fokus analitik dan konteks cukup:
  - “Pendapatan daerah Jawa Barat 2015–2024 dalam grafik garis.”
  - “Bandingkan belanja pegawai dan belanja modal provinsi di Pulau Jawa dan Sumatera 2010–2020, tampilkan share per tahun.”
  - “Top 3 provinsi dengan pendapatan tertinggi di Sumatera tahun 2020, dan berikan tren total pendapatan Sumatera 2015–2020.”

- Ciri-ciri:
  - Menyebut **setidaknya sebagian** dari:
    - rentang waktu (tahun),
    - wilayah (pulau / provinsi / kabupaten/kota),
    - jenis nilai (pendapatan / belanja / pembiayaan),
    - maksud operasi (bandingkan, share, top-N, tren, growth).
  - Bisa dijelaskan sebagai satu set operasi agregasi wajar:
    - `total`, `compare_groups`, `share`, `top_n`, `trend`, `growth`.

---

## 3. Kueri yang HARUS DITOLAK

Intent normalizer WAJIB mengembalikan `feasible = false` dan mengisi `reason_if_rejected` jika kueri termasuk salah satu kategori berikut.

### 3.1 Di luar ruang lingkup APBD warehouse

Contoh (wajib ditolak):

- Meminta data di luar APBD:
  - “Hitung pengaruh belanja pendidikan terhadap tingkat kemiskinan berdasarkan data BPS.”
  - “Berapa jumlah pegawai PNS per dinas?”
- Meminta analisis non-APBD:
  - “Buat ringkasan lengkap isi PP 12/2019.”
  - “Jelaskan sejarah otonomi daerah secara umum.”

### 3.2 Terlalu ambigu atau terlalu sedikit konteks

Jika kueri:

- Tidak menyebutkan:
  - tahun sama sekali, **dan**
  - wilayah sama sekali (pulau/provinsi/kab/kota), **dan**
  - jenis nilai (pendapatan/belanja/pembiayaan) tidak jelas, **dan**
  - operasi yang diinginkan (hanya “kasih insight dong”),
- atau hanya berbunyi sangat umum seperti:
  - “Tolong analisis APBD Indonesia.”
  - “Kasih insight menarik dari data APBD.”
  - “Gimana APBD sekarang?”

maka:

- Set `feasible = false`.
- Isi `reason_if_rejected = "Query terlalu umum/ambigu dan tidak menyebut waktu, wilayah, atau jenis nilai APBD yang jelas."` (atau kalimat sejenis).

### 3.3 Mengandung lebih dari satu “bab analitik” yang tidak terkait

Jika kueri mengandung dua atau lebih fokus yang hampir bisa jadi bab terpisah, misalnya:

- “Analisis pendapatan transfer semua provinsi 2010–2024, lalu jelaskan juga definisi Dana Desa dan buat rekomendasi kebijakan untuk Kementerian Keuangan.”
- “Buat perbandingan belanja infrastruktur antar pulau, dan sekaligus analisis dampaknya terhadap IPM.”

maka:

- Set `feasible = false`.
- Jelaskan bahwa prototipe hanya mendukung satu fokus analitik APBD per query.

### 3.4 Membutuhkan branching adaptif berdasarkan hasil query

Jika kueri memerlukan langkah:
- “kalau hasilnya X lakukan Y, kalau tidak lakukan Z” atau iterasi adaptif berdasarkan output data,

misalnya:

- “Jika belanja modal Jawa Barat 2020 lebih dari 10 triliun, bandingkan dengan DKI, kalau tidak bandingkan dengan Jawa Tengah.”
- “Cari provinsi dengan growth di atas 10%, lalu untuk setiap provinsi buat grafik rinci kabupaten/kota secara terpisah.”

maka:

- Set `feasible = false`.
- Jelaskan bahwa prototipe tidak mendukung branching adaptif berdasarkan hasil perhitungan.

---

## 4. Struktur JSON Intent (Longgar/Lax)

Model harus selalu mengembalikan **satu** objek JSON dengan struktur minimal berikut.
Field boleh diisi `null`, `[]`, atau `""` jika tidak diketahui atau tidak relevan.

```jsonc
{
  "query_original": "string",
  "query_normalized": "string",

  "feasible": true,
  "reason_if_rejected": "string, boleh kosong jika feasible = true",

  "time": {
    "from_year": 2015,
    "to_year": 2024,
    "raw": "2015-24"
  },

  "measures": [
    {
      "name": "Belanja Pegawai",
      "measure_type": "belanja",         // "pendapatan" | "belanja" | "pembiayaan" | "unknown"
      "account_hints": [
        "belanja pegawai",
        "gaji",
        "honorarium"
      ]
    }
  ],

  "regions": {
    "level": "pulau",                    // "pulau" | "provinsi" | "kabkota" | "mixed" | "unknown"
    "include_pulau": ["Jawa", "Sumatera"],
    "include_provinsi": ["Provinsi Jawa Barat"],
    "include_namapemda": [],
    "exclude_provinsi": ["Provinsi DKI Jakarta"]
  },

  "operations": [
    "compare_groups",                    // "total" | "compare_groups" | "share" | "top_n" | "trend" | "growth"
    "share",
    "top_n"
  ],

  "top_n": {
    "n": 3,
    "dimension": "provinsi"              // "provinsi" | "kabkota" | null
  },

  "constraints": {
    "jenis": "Realisasi",                // "Anggaran" | "Realisasi" | "both" | null
    "region_level": "provinsi"           // "provinsi" | "kabkota" | null
  },

  "visualization_hint": {
    "preferred": ["line", "bar"],        // "line" | "bar" | "stacked_area" | "pie" | dll (hint saja)
    "comment": "line untuk timeseries per tahun, bar untuk top-3 provinsi"
  },

  "notes_for_sql_planner": "catatan tambahan yang dapat membantu perencana SQL, boleh kosong",

  "retrieval_embedding_text": "string non-kosong untuk di-embed",
  "retrieval_hint": "string non-kosong sebagai ringkasan retrieval"
}

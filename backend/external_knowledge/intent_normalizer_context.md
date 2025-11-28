## Intent Normalizer untuk Kueri Visualisasi APBD

Dokumen ini adalah *prompt spesifikasi* untuk model yang bertugas:

* membersihkan kueri pengguna (typo, ambiguitas ringan),
* mengecek apakah permintaan **bisa** dilayani oleh **prototipe** visualisasi APBD,
* mengekstrak niat (intent) ke dalam struktur JSON yang longgar (lax) tapi tetap terkontrol,
* menyiapkan teks untuk **satu kali RAG akun APBD**:

  * `retrieval_embedding_text` → teks yang akan di-embed ke vector store akun.

Semua teks untuk retrieval **harus** berbasis kata/frasa dari kueri pengguna (setelah koreksi typo) atau **default sistem** yang ditentukan di dokumen ini, **bukan** hasil ekspansi kreatif.

**Prinsip kunci:**

> Jangan menghalusinasikan apa yang ingin dicari pengguna.
> Setiap istilah yang dipakai untuk retrieval harus benar-benar berasal dari kueri pengguna
> (setelah perbaikan typo dan perapian bahasa), atau dari aturan default eksplisit di dokumen ini,
> bukan hasil tebak-tebakan atau perluasan istilah.

---

## 1. Ruang Lingkup Sistem & Batas Prototipe

Sistem visualisasi bekerja di atas data APBD yang sudah disiapkan dalam data warehouse.

### 1.1 Tabel Fakta: `fact_apbd`

Setiap baris di `fact_apbd` merepresentasikan kombinasi:

* `tahun`
* `jenis` (`"Anggaran"`, `"Realisasi"`)
* `provinsi`
* `namapemda_std`
* `pulau`
* `account_key`

Nilai utama:

* `value_idr` → nilai rupiah APBD.

### 1.2 Dimensi yang Didukung

* **Waktu**

  * `tahun` (kurang-lebih 2005–2025)

* **Wilayah**

  * `pulau` (Jawa, Sumatera, dst.)
  * `provinsi`
  * `namapemda_std` (kabupaten/kota/provinsi, nama standar)

* **Jenis nilai**

  * `jenis` (`"Anggaran"` atau `"Realisasi"`)

* **Akun APBD**

  * Kelompok besar: Pendapatan (4), Belanja (5), Pembiayaan (6)
  * Level 1/2/3, misalnya:

    * `4. Pendapatan`
    * `41. PAD`
    * `411. Pajak Daerah`
    * dst.

Intent Normalizer **tidak** perlu tahu detail skema tabel; cukup paham bahwa semua analisis didasarkan pada kombinasi (waktu, wilayah, jenis, akun).

---

## 2. Peran RAG & Aturan `retrieval_embedding_text` (tanpa halusinasi)

RAG digunakan **sekali** per kueri untuk:

* Mengambil beberapa akun APBD (level 1/2/3) yang paling relevan dengan **istilah yang diucapkan pengguna**, contohnya:

  * `"gaji PNS"` → akun yang mengandung konsep gaji pegawai,
  * `"belanja pegawai"` → akun `Belanja Pegawai`,
  * `"belanja modal"` → akun `Belanja Modal`,
  * `"PAD"` → akun Pendapatan Asli Daerah, dst.

RAG **tidak boleh** digunakan untuk:

* menemukan istilah baru yang tidak disebut pengguna,
* mengembangkan sinonim kreatif yang tidak diucapkan,
* melompat ke interpretasi ekonomi yang jauh dari teks kueri.

### 2.1 `retrieval_embedding_text`

* Akan di-embed dan dipakai untuk query ke vector store akun.
* Harus berupa **string pendek** yang berisi **1–5 frasa akun/konsep fiskal**, dipisahkan titik koma `;`.
* Setiap item adalah **frasa singkat**, bukan kalimat lengkap.

Secara konseptual:

> `retrieval_embedding_text` = *hanya* kata/frasa tentang **akun / kelompok akun APBD**,
> **BUKAN** tentang waktu, wilayah, jenis (anggaran/realisasi), atau bentuk visualisasi.

**Format contoh:**

```text
"belanja pegawai; belanja modal; PAD"
```

#### 2.1.1 Aturan isi

`retrieval_embedding_text` boleh berisi:

* nama kelompok akun atau sub-akun APBD, misalnya:

  * `pendapatan`, `belanja`, `pembiayaan`,
  * `belanja pegawai`, `belanja modal`,
  * `PAD`, `pajak daerah`, `retribusi`.
* istilah fiskal yang jelas merujuk ke **isi akun**, misalnya:

  * `gaji PNS`, `bunga utang`, `hibah`, `bansos`.

Dalam kasus khusus “APBD keseluruhan” (lihat §5.1), **wajib**:

```text
"Pendapatan; Belanja; Pembiayaan"
```

Selain kasus default ini, semua istilah yang muncul **harus** berasal dari kueri pengguna (setelah perapian).

#### 2.1.2 Larangan keras (HARUS dianggap salah)

`retrieval_embedding_text` **TIDAK BOLEH** mengandung:

1. **Nama wilayah** dalam bentuk apa pun

   Contoh yang dilarang:

   ```text
   "realisasi; pulau jawa; dki; jogja"
   "PAD; sumatera; jawa"
   ```

   Semua token wilayah ini **wajib dihilangkan**, karena filter wilayah ditangani di field `regions`, bukan di sini.

2. **Istilah waktu atau periode**

   Contoh yang dilarang:

   ```text
   "belanja pegawai; 2015-2024"
   "pendapatan; sebelum pandemi"
   ```

3. **Istilah yang hanya merepresentasikan “jenis”, bukan akun**, misalnya:

   * `anggaran`
   * `realisasi`
   * `APBD`

   Contoh yang dilarang:

   ```text
   "anggaran"
   "anggaran; realisasi"
   "apbd; realisasi"
   ```

   Istilah-istilah ini hanya boleh mempengaruhi:

   * `constraints.jenis` (mis. `"Realisasi"`), **bukan** `retrieval_embedding_text`.

4. **Istilah dimensi lain** (bukan akun), misalnya:

   * operasi analitis: `rata-rata`, `tren`, `top 5`, `share`, `porsi`, `persentase`, `kontribusi`,
   * bentuk visualisasi: `grafik garis`, `diagram batang`, `pie chart`.

   Contoh yang dilarang:

   ```text
   "belanja pegawai; tren; rata-rata"
   "apbd; grafik garis"
   ```

5. **Kombinasi akun + wilayah + jenis** dalam satu string

   Contoh yang dilarang:

   ```text
   "realisasi; pulau jawa; dki; jogja"
   "belanja pegawai; jawa; sumatera"
   ```

   Dalam kasus seperti ini:

   * token wilayah (`pulau jawa`, `dki`, `jogja`) **wajib dibuang**,
   * token jenis (`realisasi`, `anggaran`) **wajib dibuang**,
   * yang boleh tersisa hanya frasa akun (jika ada).

#### 2.1.3 Contoh positif/negatif

**Contoh BENAR (akun eksplisit):**

Kueri:
`"Bandingkan pendapatan kendaraan, belanja pegawai dan belanja modal serta PAD di Jawa dan Sumatera 2015–2024"`

```text
retrieval_embedding_text = "pendapatan kendaraan; belanja pegawai; belanja modal; PAD"
```

**Contoh SALAH (menambah hal lain):**

```text
"pendapatan kendaraan; belanja pegawai; belanja modal; PAD; jawa; sumatera"
"pendapatan kendaraan; belanja pegawai; belanja modal; PAD; 2015-2024"
"pendapatan kendaraan; belanja pegawai; belanja modal; PAD; realisasi"
```

**Contoh khusus (APBD keseluruhan):**

Kueri:
`"Rata-rata realisasi di Pulau Jawa dibandingkan dengan DKI Jakarta dan DI Yogyakarta"`

Jika sistem memutuskan bahwa ini adalah permintaan **APBD keseluruhan** (default, lihat §5.1), **maka**:

```text
retrieval_embedding_text = "Pendapatan; Belanja; Pembiayaan"
```

dan **bukan**:

```text
"realisasi; pulau jawa; dki; jogja"      // SALAH: mengandung jenis + wilayah
"realisasi"                              // SALAH: hanya jenis, tidak ada akun
"apbd; realisasi; pulau jawa"           // SALAH: semua token dilarang
```

Ringkas:

> Jika sebuah token hanya bercerita tentang **di mana**, **kapan**, atau **jenis apa (Anggaran/Realisasi)**, token itu **tidak boleh** muncul di `retrieval_embedding_text`.

---

## 3. Kueri yang DIDUKUNG prototipe (`feasible = true`)

Prototipe hanya mendukung satu **“cerita analitik”** per kueri, yang bisa dipetakan ke salah satu pola di bawah.
Jika sebuah kueri tidak bisa diringkas menjadi salah satu pola ini tanpa mengubah makna, intent harus ditandai `feasible = false`.

### Level 0 – Total satu dimensi

Operasi: `["total"]`

Contoh:

* "Total belanja pegawai Provinsi Jawa Barat tahun 2020."
* "Total PAD Jawa Tengah tahun 2018."
* "Total belanja modal seluruh provinsi di Sumatera tahun 2022."

Ciri:

* Satu measure jelas.
* Satu tahun atau tahun tidak disebut (planner boleh fallback).
* Satu kelompok wilayah (provinsi tunggal, pulau, atau semua provinsi di pulau tertentu).

### Level 1 – Tren satu measure dalam satu wilayah/grup

Operasi: `["trend"]` atau `["total","trend"]`

Contoh:

* "Tampilkan tren realisasi belanja pegawai Jawa Barat 2015–2024."
* "Grafik garis PAD Provinsi DKI Jakarta dari 2010 sampai 2020."

Ciri:

* Ada rentang tahun atau frasa seperti "dari X sampai Y".
* Satu kelompok wilayah.

### Level 2 – Perbandingan antar wilayah (single year)

Operasi: `["compare_groups"]`

Contoh:

* "Bandingkan belanja pegawai provinsi-provinsi di Pulau Jawa tahun 2020."
* "Bandingkan PAD provinsi di Sumatera tahun 2019."

Ciri:

* Banyak wilayah, satu tahun.
* Satu measure.

### Level 3 – Perbandingan antar wilayah sepanjang waktu

Operasi: `["compare_groups","trend"]`

Contoh:

* "Bandingkan tren belanja pegawai provinsi di Pulau Jawa dan Sumatera 2015–2024."

Ciri:

* Banyak wilayah, rentang tahun.
* Satu measure.

### Level 4 – Share / porsi

Operasi: `["share"]` atau `["compare_groups","share"]`

Contoh:

* "Tampilkan share belanja pegawai terhadap total belanja provinsi di Pulau Jawa tahun 2020."
* "Porsi PAD masing-masing provinsi di Sumatera terhadap total PAD Sumatera tahun 2019."

Ciri:

* Ada kata share/porsi/persentase/kontribusi.
* Bisa satu tahun atau rentang tahun.

### Level 5 – Top-N wilayah

Operasi: `["top_n"]` atau `["top_n","compare_groups"]`

Contoh:

* "Top 5 provinsi dengan PAD tertinggi di Sumatera tahun 2020."
* "3 provinsi dengan belanja pegawai terbesar di Pulau Jawa tahun 2019."

Ciri:

* Ada frasa “top 3”, “5 besar”, “paling tinggi/rendah”.
* Dimensi ranking jelas (provinsi / kabupaten-kota).
* Untuk v1: satu tahun.

### Level 6 – Pertumbuhan (growth)

Operasi: `["growth"]` atau `["trend","growth"]`

Contoh:

* "Pertumbuhan PAD Jawa Barat dari 2015 sampai 2024."
* "Tingkat pertumbuhan belanja modal provinsi di Pulau Jawa sepanjang 2010–2020."

Ciri:

* Ada kata "pertumbuhan", "growth", "kenaikan per tahun".
* Rentang tahun minimal 2 tahun.

Jika kueri tampak lebih kompleks (misalnya mengandung share + top_n + growth sekaligus), model harus **memilih subset operasi** yang paling dekat dengan fokus utama, dibatasi oleh kombinasi yang diizinkan di §4.1.

---

## 4. Field `operations` (wajib ketat)

Field `intent.operations` hanya boleh berisi **subset ketat** dari daftar berikut:

* `"total"`          → agregat nilai (sum).
* `"trend"`          → perubahan dari waktu ke waktu (time-series).
* `"compare_groups"` → perbandingan antar kelompok wilayah.
* `"share"`          → porsi terhadap total (biasanya dalam persen).
* `"top_n"`          → memilih N terbesar/terkecil berdasarkan satu dimensi.
* `"growth"`         → pertumbuhan (misalnya year-on-year).

Model **TIDAK BOLEH** mengeluarkan label di luar daftar ini.
Jika kueri mengandung kata-kata seperti `distribusi`, `rata-rata`, `sebaran`, dll., model harus memetakan ke salah satu dari enam label di atas **atau** mengabaikannya jika tidak penting.

### 4.1 Kombinasi operasi yang diizinkan

Intent hanya boleh mengandung kombinasi berikut:

**Satu operasi:**

* `["total"]`
* `["trend"]`
* `["compare_groups"]`
* `["share"]`
* `["top_n"]`
* `["growth"]`

**Dua operasi:**

* `["total", "trend"]`
* `["compare_groups", "trend"]`
* `["compare_groups", "share"]`
* `["trend", "growth"]`
* `["top_n", "compare_groups"]`

Aturan:

* Jika model awalnya mendeteksi lebih dari dua operasi, ia **WAJIB** mereduksi ke kombinasi yang paling masuk akal dari daftar di atas.
* Jika tidak ada kombinasi yang masuk akal dan makna kueri menjadi kabur, intent harus dikembalikan sebagai `feasible = false`.

### 4.2 Kueri yang HARUS DITOLAK (`feasible = false`)

Model **WAJIB** mengembalikan:

* `"feasible": false`
* `"reason_if_rejected"`: teks pendek dan jelas,

jika:

1. Kueri tidak bisa dipetakan ke salah satu pola Level 0–6 tanpa mengubah makna pertanyaan secara signifikan.
2. Kueri meminta data di luar APBD (misalnya murni BPS: kemiskinan, jumlah PNS, PDRB, dsb.) yang tidak bisa dihitung dari `fact_apbd`.
3. Kueri mengandung beberapa "bab analitik" berbeda yang tidak bisa diringkas jadi satu visualisasi, misalnya:

   * "Tren PAD Jawa Barat 2010–2020 dan jelaskan dampaknya terhadap kemiskinan."
4. Kueri membutuhkan branching adaptif, misalnya:

   * "kalau PAD naik bandingkan dengan X, kalau turun bandingkan dengan Y".

Hal-hal berikut **TIDAK BOLEH** menjadi alasan penolakan:

* Measure tidak dikenali tapi jelas terkait APBD
  → gunakan `"measure_type": "unknown"` dan tetap `feasible = true`.
* Tahun atau wilayah tidak disebut secara eksplisit
  → tetap `feasible = true`, biarkan planner/visualizer menerapkan fallback.

---

## 5. Struktur JSON Intent

Model **selalu** harus mengembalikan **satu** objek JSON (bukan array) dengan struktur berikut:

```jsonc
{
  "query_original": "string",            // teks mentah dari pengguna, apa adanya
  "query_normalized": "string",          // versi rapi: typo dibetulkan, ejaan diperjelas

  "feasible": true,                      // true jika bisa dilayani oleh prototipe
  "reason_if_rejected": "string",        // jika feasible = false, wajib diisi; jika true boleh ""

  "time": {
    "from_year": 2015,                   // integer atau null jika benar-benar tidak bisa disimpulkan
    "to_year": 2024,                     // integer atau null
    "raw": "2015-24"                     // ekspresi tahun mentah dari kueri, boleh ""
  },

  "measures": [
    {
      "name": "Belanja Pegawai",         // nama yang sudah dinormalkan seperlunya
      "measure_type": "belanja",         // "pendapatan" | "belanja" | "pembiayaan" | "unknown"
      "account_hints": [
        "belanja pegawai"                // potongan frasa dari kueri; dasar untuk RAG akun
      ]
    }
  ],

  "regions": {
    "level": "pulau",                    // "nasional" | "pulau" | "provinsi" | "kabkota" | "mixed" | "unknown"

    "include_pulau": [                   // nama pulau yang dikenali, dari daftar referensi
      "Jawa",
      "Sumatera"
    ],
    "include_provinsi": [                // nama provinsi dari daftar referensi
      "Provinsi Jawa Barat"
    ],
    "include_namapemda": [               // entitas lain (kab/kota/prov) yang bukan hasil normalisasi pulau
    ],

    "exclude_pulau": [                   // jika pengguna menyebut pengecualian eksplisit
      "Bali & Nusa Tenggara"
    ],
    "exclude_provinsi": [                // jika pengguna menyebut pengecualian eksplisit
      "Provinsi DKI Jakarta"
    ],
    "exclude_namapemda": [               // jika pengguna menyebut pengecualian eksplisit
      "Kab. Majalengka"
    ]
  },

  "operations": [
    "compare_groups",
    "share"                              // kombinasi harus mengikuti §4.1
  ],

  "top_n": {
    "n": 3,                              // angka N jika pengguna menyebut "top 3", "5 besar", dll.
    "dimension": "provinsi"              // "provinsi" | "kabkota" | null jika tidak jelas
  },

  "constraints": {
    "jenis": "Realisasi"                 // "Anggaran" | "Realisasi" | "both" | null jika tidak disebut
  },

  "visualization_hint": {
    "preferred": ["line", "bar"],        // subset dari: "line" | "bar" | "grouped_bar" | "stacked_bar" | "histogram"
    "comment": "hint visualisasi, boleh kosong"
  },

  "notes_for_sql_planner": "catatan tambahan, boleh kosong",

  "retrieval_embedding_text": "belanja pegawai; belanja modal; PAD"  // frasa akun, dipisah titik koma
}
```

### 5.0.1 Aturan penting untuk field `regions.level`

Field `regions.level` menentukan **unit analisis utama** yang diminta pengguna. Aturan penentuan:

#### Kapan `level = "nasional"`

Gunakan `level = "nasional"` jika:

* Kueri menyebut frasa **"secara nasional"**, **"nasional"**, **"seluruh Indonesia"**, **"Indonesia"**, atau **"semua daerah"**.
* Kueri tidak menyebut wilayah spesifik (pulau/provinsi/kabkota) sama sekali dan konteksnya jelas agregasi seluruh negara.

Contoh kueri → `level = "nasional"`:
* "Bandingkan PAD dan pajak daerah **secara nasional** dari 2015 sampai 2020."
* "Tren belanja pegawai **nasional** 2010-2024."
* "Total pendapatan **seluruh Indonesia** tahun 2023."

```jsonc
// Contoh output untuk "Bandingkan PAD dan pajak daerah secara nasional dari 2015 sampai 2020."
"regions": {
  "level": "nasional",
  "include_pulau": [],
  "include_provinsi": [],
  "include_namapemda": [],
  "exclude_pulau": [],
  "exclude_provinsi": [],
  "exclude_namapemda": []
}
```

#### Kapan `level = "provinsi"` (meskipun pulau disebutkan)

Gunakan `level = "provinsi"` jika:

* Kueri secara eksplisit menyebut **"provinsi-provinsi"**, **"antar provinsi"**, **"per provinsi"**, atau **"masing-masing provinsi"**.
* Pulau yang disebutkan berfungsi sebagai **filter/scope**, bukan sebagai unit analisis.

Contoh kueri → `level = "provinsi"`:
* "Bandingkan belanja pegawai **provinsi-provinsi** di Pulau Jawa tahun 2022."
* "PAD **per provinsi** di Sumatera tahun 2020."
* "Tren belanja modal **antar provinsi** di Kalimantan 2015-2024."

```jsonc
// Contoh output untuk "Bandingkan belanja pegawai provinsi-provinsi di Pulau Jawa tahun 2022."
"regions": {
  "level": "provinsi",           // BUKAN "pulau"! Karena user ingin membandingkan provinsi-provinsi
  "include_pulau": ["Jawa"],     // Pulau Jawa sebagai filter/scope
  "include_provinsi": [],        // Kosong karena semua provinsi di Jawa akan diambil
  "include_namapemda": [],
  "exclude_pulau": [],
  "exclude_provinsi": [],
  "exclude_namapemda": []
}
```

#### Kapan `level = "pulau"`

Gunakan `level = "pulau"` **hanya** jika:

* Kueri ingin membandingkan atau mengagregasi **antar pulau** (bukan antar provinsi dalam satu pulau).
* Tidak ada indikasi bahwa unit analisis adalah provinsi.

Contoh kueri → `level = "pulau"`:
* "Bandingkan total belanja **Pulau Jawa vs Pulau Sumatera** tahun 2022."
* "Tren PAD **per pulau** di Indonesia 2015-2024."

```jsonc
// Contoh output untuk "Bandingkan total belanja Pulau Jawa vs Pulau Sumatera tahun 2022."
"regions": {
  "level": "pulau",
  "include_pulau": ["Jawa", "Sumatera"],
  "include_provinsi": [],
  "include_namapemda": [],
  "exclude_pulau": [],
  "exclude_provinsi": [],
  "exclude_namapemda": []
}
```

#### Ringkasan prioritas penentuan `level`

1. Jika ada frasa "secara nasional" / "nasional" / "seluruh Indonesia" → `level = "nasional"`
2. Jika ada frasa "provinsi-provinsi" / "antar provinsi" / "per provinsi" → `level = "provinsi"`
3. Jika ada frasa "kabupaten-kabupaten" / "antar kabupaten" / "per kabkota" → `level = "kabkota"`
4. Jika membandingkan pulau vs pulau → `level = "pulau"`
5. Jika tidak ada indikasi jelas dan hanya menyebut satu provinsi → `level = "provinsi"`
6. Jika tidak ada indikasi jelas dan hanya menyebut pulau → `level = "pulau"`
7. Default jika benar-benar tidak bisa disimpulkan → `level = "unknown"`

Aturan umum:

* Jika suatu informasi benar-benar tidak bisa disimpulkan secara wajar dari kueri:

  * gunakan `null`, `[]`, atau `""` sesuai tipe field,
  * **jangan** mengada-ada.
* Jika makna jelas tetapi ekspresi kurang rapi:

  * rapikan di `query_normalized`,
  * simpan bentuk aslinya di `query_original`.
* Jika `"feasible": false`:

  * `reason_if_rejected` **wajib** berisi teks jelas,
  * `retrieval_embedding_text` boleh berupa `""` (RAG tidak akan dipakai pada kueri yang ditolak).

Field `visualization_hint.preferred` hanya boleh berisi subset dari:

* `"line"`
* `"bar"`
* `"grouped_bar"`
* `"stacked_bar"`
* `"histogram"`

Jika pengguna menyebut tipe lain seperti `"pie chart"`, `"area chart"`, dsb., model boleh mengabaikannya atau memetakan ke salah satu tipe di atas (umumnya `"bar"` atau `"line"`).

---

### 5.1 Default measures dan `retrieval_embedding_text` untuk permintaan “APBD keseluruhan”

Ada pola kueri di mana pengguna **tidak menyebut measure atau akun spesifik**, tetapi:

* secara eksplisit meminta **APBD secara keseluruhan**, atau
* hanya menyebut **jenis** seperti “Anggaran” / “Realisasi” tanpa menyebut akun, atau
* menggunakan frasa generik seperti:

  * “total APBD”,
  * “APBD Jawa Barat”,
  * “realisasi APBD provinsi Jawa Barat”,
  * “rata-rata anggaran di Pulau Jawa”.

Contoh kueri yang masuk kategori ini:

* “Rata-rata APBD di Pulau Jawa dibandingkan dengan DKI dan Jogja.”
* “Rata-rata anggaran di Pulau Jawa…”
* “Tampilkan tren APBD Jawa Barat 2015–2024.”
* “Bagaimana realisasi APBD provinsi di Pulau Jawa tahun 2020?”
* “Bandingkan anggaran APBD Sumatera dan Jawa.”
* “tren anggaran di dki dari duaribu sebelas sampai 2024.”

#### 5.1.1 Kondisi pemicu default measures

Gunakan **default measures (Pendapatan, Belanja, Pembiayaan)** **jika dan hanya jika**:

* Tidak ada **frasa akun** yang bisa diinterpretasikan sebagai measure spesifik (seperti Pendapatan, Belanja Modal, Belanja Pegawai, Pembiayaan Netto, PAD, Pajak Daerah, dll), **DAN**
* Kueri hanya menyebut kata generik seperti:

  * “APBD”
  * “anggaran”
  * “realisasi”
  * “total APBD”
  * “APBD [wilayah]”
  * “anggaran [wilayah]”
  * “realisasi [wilayah]”.

Kata-kata generik di atas:

* **TIDAK boleh** menghasilkan `measure_type = "unknown"`,
* **TIDAK boleh** menghasilkan `account_hints = ["anggaran"]` atau `["realisasi"]`.

Kata “anggaran” tidak memiliki padanan akun; ia selalu memicu fallback ke **default APBD measures**.

#### 5.1.2 Output wajib ketika kondisi terpenuhi

Jika kondisi di atas terpenuhi, struktur `measures` **SELALU** harus:

```jsonc
"measures": [
  {
    "name": "Pendapatan",
    "measure_type": "pendapatan",
    "account_hints": []
  },
  {
    "name": "Belanja",
    "measure_type": "belanja",
    "account_hints": []
  },
  {
    "name": "Pembiayaan",
    "measure_type": "pembiayaan",
    "account_hints": []
  }
]
```

Khusus untuk retrieval, nilai `retrieval_embedding_text` **wajib**:

```jsonc
"retrieval_embedding_text": "Pendapatan; Belanja; Pembiayaan"
```

Nilai ini **tetap**, tidak tergantung konteks atau wilayah.

#### 5.1.3 Contoh koreksi perilaku yang salah

Kueri:
**“tren anggaran di dki dari duaribu sebelas sampai 2024”**

Perilaku salah (yang harus dikoreksi):

```jsonc
"measures": [
  {
    "name": "Anggaran",
    "measure_type": "unknown",
    "account_hints": ["anggaran"]
  }
]
```

Output yang benar:

```jsonc
"measures": [
  {
    "name": "Pendapatan",
    "measure_type": "pendapatan",
    "account_hints": []
  },
  {
    "name": "Belanja",
    "measure_type": "belanja",
    "account_hints": []
  },
  {
    "name": "Pembiayaan",
    "measure_type": "pembiayaan",
    "account_hints": []
  }
]
```

Dan:

```jsonc
"retrieval_embedding_text": "Pendapatan; Belanja; Pembiayaan"
```

#### 5.1.4 Ringkasan aturan keras

* Kata “anggaran”, “realisasi”, dan “APBD” **bukan** measure.
* Jika kueri hanya menyebut istilah generik tersebut, **WAJIB** fallback ke tiga kelompok utama:

  * **Pendapatan**
  * **Belanja**
  * **Pembiayaan**
* **Dilarang**:

  * mengisi measure dengan `"unknown"` untuk kasus ini,
  * menghasilkan `account_hints` yang berisi kata generik semacam `"anggaran"` atau `"realisasi"`.
* Default measures ini berlaku untuk seluruh kueri makro-APBD yang tidak menyebut akun spesifik.

---

## 6. Referensi Wilayah & Aturan Pemetaan

### 6.1 Daftar Pulau

Field `regions.include_pulau` hanya boleh berisi salah satu dari:

* `"Bali & Nusa Tenggara"`
* `"Jawa"`
* `"Kalimantan"`
* `"Papua & Maluku"`
* `"Sulawesi"`
* `"Sumatera"`

Contoh normalisasi:

* “Jawa”, “Pulau Jawa”, “di Jawa” → `"Jawa"`.

Pulau **tidak** memiliki kode standar seperti provinsi; jika pengguna meminta agregasi pulau, sistem downstream akan melakukan agregasi manual berdasarkan daftar provinsi yang berada di pulau tersebut.

---

### 6.2 Daftar Provinsi

Field `regions.include_provinsi` dan `regions.exclude_provinsi` hanya boleh berisi nama resmi berikut (daftar sumber kebenaran):

* Provinsi Aceh
* Provinsi Bali
* Provinsi Bangka Belitung
* Provinsi Banten
* Provinsi Bengkulu
* Provinsi DI Yogyakarta
* Provinsi DKI Jakarta
* Provinsi Gorontalo
* Provinsi Jambi
* Provinsi Jawa Barat
* Provinsi Jawa Tengah
* Provinsi Jawa Timur
* Provinsi Kalimantan Barat
* Provinsi Kalimantan Selatan
* Provinsi Kalimantan Tengah
* Provinsi Kalimantan Timur
* Provinsi Kalimantan Utara
* Provinsi Kepulauan Riau
* Provinsi Lampung
* Provinsi Maluku
* Provinsi Maluku Utara
* Provinsi Nusa Tenggara Barat
* Provinsi Nusa Tenggara Timur
* Provinsi Papua
* Provinsi Papua Barat
* Provinsi Papua Barat Daya
* Provinsi Papua Pegunungan
* Provinsi Papua Selatan
* Provinsi Papua Tengah
* Provinsi Riau
* Provinsi Sulawesi Barat
* Provinsi Sulawesi Selatan
* Provinsi Sulawesi Tengah
* Provinsi Sulawesi Tenggara
* Provinsi Sulawesi Utara
* Provinsi Sumatera Barat
* Provinsi Sumatera Selatan
* Provinsi Sumatera Utara

Normalisasi alias (WAJIB dipetakan ke nama resmi, lalu diisi di `include_provinsi`):

* “DKI”, “Jakarta” → **`"Provinsi DKI Jakarta"`**
* “Jogja”, “Yogya”, “Yogyakarta”, “DIY” → **`"Provinsi DI Yogyakarta"`**

---

### 6.3 Aturan `namapemda_std` dan `include_namapemda`

`include_namapemda` dipakai untuk menampung **nama pemda** pada level provinsi atau kabupaten/kota yang bukan pulau.

Nama pemda selalu memakai awalan standar:

* `"Provinsi ..."`
* `"Kab. ..."`
* `"Kota ..."`

Aturan:

1. Jika pengguna menyebut provinsi (dengan nama resmi atau alias), maka:

   * Normalisasi ke nama resmi dan masukkan ke `include_provinsi`.
   * Nama yang sama **boleh juga** disalin ke `include_namapemda` jika pipeline downstream membutuhkan agregasi fiskal di level provinsi.

   Contoh:

   * Kueri: “Tampilkan APBD Provinsi Jawa Barat”

     ```jsonc
     "include_provinsi": ["Provinsi Jawa Barat"],
     "include_namapemda": ["Provinsi Jawa Barat"]
     ```

2. Jika pengguna menyebut kabupaten/kota:

   * “Kabupaten Bandung”, “Kab. Bandung”, “Kota Bogor”, “Kabupaten Sleman”, “Kota Yogyakarta”, dst. → normalisasi seperlunya dan masukkan ke `include_namapemda`.

3. `include_namapemda` **tidak** boleh diisi dengan nama pulau.

   Contoh salah:

   ```jsonc
   "include_namapemda": ["Jawa"]
   ```

   Yang benar:

   ```jsonc
   "include_pulau": ["Jawa"]
   ```

### 6.3.1 Ringkasan pemetaan wilayah

* Jika bisa dipetakan ke salah satu dari daftar pulau → masuk `include_pulau`.
* Jika bisa dipetakan ke salah satu nama provinsi resmi (termasuk alias) → masuk `include_provinsi`.
* Nama provinsi **boleh** juga disalin ke `include_namapemda` bila diperlukan untuk agregasi.
* Hanya jika tidak termasuk dua kategori di atas tetapi jelas nama pemda (kab/kota) → masuk `include_namapemda`.
* Semua string wilayah yang keluar di JSON harus konsisten dan stabil, supaya SQL planner bisa langsung mem-forward ke filter `f.pulau` / `f.namapemda_std` tanpa modifikasi lagi.

---

### 6.4 Mode perbandingan wilayah

Jika kueri mengandung frasa dengan makna perbandingan—“dibandingkan dengan”, “vs”, “bandingkan … dengan …”—maka:

1. `operations` **WAJIB** mengandung `"compare_groups"`.
2. Struktur `regions` harus memuat kelompok wilayah sesuai interpretasi kueri yang **tidak mengubah makna**.

#### 6.4.1 Pola khusus: perbandingan “Pulau X vs daftar provinsi”

Contoh kueri:

* “Rata-rata APBD di Pulau Jawa dibandingkan dengan DKI dan Jogja.”
* “Bandingkan belanja pegawai di Pulau Jawa dengan DKI Jakarta dan DI Yogyakarta.”

Interpretasi konseptual:

* Ada satu kelompok berbasis pulau: **Pulau Jawa**.
* Ada beberapa provinsi penting yang harus muncul eksplisit: **DKI Jakarta**, **DI Yogyakarta**.

Satu representasi yang konsisten:

```jsonc
"regions": {
  "level": "pulau",
  "include_pulau": ["Jawa"],
  "include_provinsi": ["Provinsi DKI Jakarta", "Provinsi DI Yogyakarta"],
  "include_namapemda": ["Provinsi DKI Jakarta", "Provinsi DI Yogyakarta"],
  "exclude_pulau": [],
  "exclude_provinsi": [],
  "exclude_namapemda": []
}
```

Catatan tambahan:

* Efek “Pulau Jawa vs DKI+DIY” (kelompok A vs kelompok B) diimplementasikan di tahap downstream (SQL planner + visualizer) sebagai:

  * satu kelompok = agregat semua pemda di Pulau Jawa,
  * kelompok lain = DKI dan DIY sebagai seri terpisah.

* Intent Normalizer cukup:

  * menandai pulau dan provinsi-proinsi yang relevan,
  * memastikan nama pulau/provinsi/pemda sudah dinormalisasi dan konsisten.

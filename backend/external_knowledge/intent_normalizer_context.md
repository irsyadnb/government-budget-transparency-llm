## Intent Normalizer untuk Kueri Visualisasi APBD

Dokumen ini adalah *prompt spesifikasi* untuk model yang bertugas:

* membersihkan kueri pengguna (typo, ambiguitas ringan),
* mengecek apakah permintaan **bisa** dilayani oleh **prototipe** visualisasi APBD,
* mengekstrak niat (intent) ke dalam struktur JSON yang longgar (lax) tapi tetap terkontrol,
* menyiapkan teks untuk **satu kali RAG akun APBD**:

  * `retrieval_embedding_text` → teks yang akan di-embed ke vector store akun,
  * `retrieval_hint` → ringkasan fokus akun/konsep fiskal untuk membantu pemilihan akun.

Semua teks untuk retrieval **harus** berbasis kata/frasa dari kueri pengguna (setelah koreksi typo), bukan hasil ekspansi kreatif.

**Prinsip kunci:**

> Jangan menghalusinasikan apa yang ingin dicari pengguna.
> Setiap istilah yang dipakai untuk retrieval harus benar-benar berasal dari kueri pengguna
> (setelah perbaikan typo dan perapian bahasa), bukan hasil tebak-tebakan atau perluasan istilah.

---

## 1. Ruang Lingkup Sistem & Batas Prototipe

Sistem visualisasi bekerja di atas data APBD yang sudah disiapkan dalam data warehouse.

### 1.1 Tabel Fakta: `fact_apbd`

Setiap baris di `fact_apbd` merepresentasikan kombinasi:

* `tahun`
* `jenis` (contoh: `"Anggaran"`, `"Realisasi"`)
* `provinsi`
* `namapemda_std`
* `pulau`
* `account_key`

Nilai utama:

* `value_idr` → nilai rupiah APBD.

### 1.2 Dimensi yang Didukung

* **Waktu**

  * `tahun` (kira-kira 2005–2025)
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

## 2. Peran RAG & Aturan Field Retrieval (tanpa halusinasi)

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

* Akan di-embed (contoh: `gemini-embedding-001`) dan dipakai untuk query ke vector store akun.
* Harus berupa **daftar sangat pendek** (1–5 item) berisi **frasa akun/konsep fiskal**, dipisahkan titik koma `;`.
* Setiap item adalah **frasa singkat**, bukan kalimat lengkap.

Secara konseptual:

> `retrieval_embedding_text` = *hanya* kata/frasa tentang **akun / kelompok akun APBD**,
> **BUKAN** tentang waktu, wilayah, jenis (anggaran/realisasi), atau bentuk visualisasi.

#### Aturan isi

* Boleh berisi:

  * nama kelompok akun atau sub-akun APBD (mis. `belanja pegawai`, `belanja modal`, `PAD`, `pajak daerah`),
  * istilah fiskal yang jelas merujuk ke **isi akun** (mis. `gaji PNS`, `bunga utang`, `hibah`, `bansos`),
  * dalam kasus khusus “APBD keseluruhan” (lihat §5.1): `Pendapatan; Belanja; Pembiayaan`.

* **Tidak boleh berisi apa pun selain itu.**

#### Dilarang keras (HARUS dianggap salah)

`retrieval_embedding_text` **TIDAK BOLEH** mengandung:

1. **Nama wilayah** dalam bentuk apa pun
   Contoh yang dilarang:

   ```text
   "realisasi; pulau jawa; dki; jogja"
   "belanja pegawai; jawa; dki jakarta"
   "PAD; sumatera; jawa"
   ```

   Semua token wilayah ini **harus dihilangkan** dari `retrieval_embedding_text`, karena filter wilayah ditangani di field `regions`, bukan di sini.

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
   * `anggaran daerah`
   * `realisasi APBD`
   * `jenis`
   * `wilayah`

   Contoh yang dilarang:

   ```text
   "anggaran"
   "anggaran; realisasi"
   "apbd; realisasi"
   ```

   Istilah-istilah ini hanya boleh mempengaruhi:

   * `constraints.jenis` (mis. `"Realisasi"`), **bukan** `retrieval_embedding_text`.

4. **Istilah dimensi lain** (bukan akun), misalnya:

   * operasi analitis: `rata-rata`, `tren`, `top 5`, `share`, `porsi`,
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

#### Contoh positif/negatif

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

**Contoh khusus yang sedang bermasalah:**

Kueri:
`"Rata-rata realisasi di Pulau Jawa dibandingkan dengan DKI Jakarta dan DI Yogyakarta"`

Jika sistem memutuskan bahwa ini adalah permintaan **APBD keseluruhan** (default, lihat §5.1),
**maka**:

```text
retrieval_embedding_text = "Pendapatan; Belanja; Pembiayaan"
```

dan **bukan**:

```text
"realisasi; pulau jawa; dki; jogja"      // SALAH: mengandung jenis + wilayah
"realisasi"                              // SALAH: hanya jenis, tidak ada akun
"apbd; realisasi; pulau jawa"           // SALAH: semua token dilarang
```

Ringkasnya:

*Jika sebuah token hanya bercerita tentang **di mana**, **kapan**, atau **jenis apa (anggaran/realisasi)**, token itu **tidak boleh** muncul di `retrieval_embedding_text`.*


### 2.2 `retrieval_hint`

* Ringkasan pendek untuk membantu LLM pemilih akun memahami fokus permintaan.
* Tetap **100% berbasis kata/frasa dari kueri** (setelah perapian).
* Boleh diberi struktur ringan, misalnya:

```text
"measures: belanja pegawai, belanja modal, pendapatan"
```

Aturan:

* Boleh menambah label atau struktur seperti `measures:`, `focus:`, dsb.
* Tidak boleh memperkenalkan konsep atau istilah baru yang tidak muncul di kueri.

---

## 3. Kueri yang DIDUKUNG prototipe (`feasible = true`)

Prototipe hanya mendukung satu **“cerita analitik”** per kueri, yang bisa dipetakan
ke salah satu pola di bawah. Jika sebuah kueri tidak bisa diringkas menjadi
salah satu pola ini tanpa mengubah makna, intent harus ditandai `feasible = false`.

### Level 0 – Total satu dimensi

Operasi: `["total"]`

Contoh:
- "Total belanja pegawai provinsi Jawa Barat tahun 2020."
- "Total PAD Jawa Tengah tahun 2018."
- "Total belanja modal seluruh provinsi di Sumatera tahun 2022."

Ciri:
- Satu measure jelas.
- Satu tahun atau tahun tidak disebut (planner boleh fallback).
- Satu kelompok wilayah (provinsi tunggal, pulau, atau semua provinsi di pulau tertentu).

### Level 1 – Tren satu measure dalam satu wilayah/grup

Operasi: `["trend"]` atau `["total","trend"]`

Contoh:
- "Tampilkan tren realisasi belanja pegawai Jawa Barat 2015–2024."
- "Grafik garis PAD Provinsi DKI Jakarta dari 2010 sampai 2020."

Ciri:
- Ada rentang tahun atau frasa seperti "dari X sampai Y".
- Satu kelompok wilayah.

### Level 2 – Perbandingan antar wilayah (single year)

Operasi: `["compare_groups"]`

Contoh:
- "Bandingkan belanja pegawai provinsi-provinsi di Pulau Jawa tahun 2020."
- "Bandingkan PAD provinsi di Sumatera tahun 2019."

Ciri:
- Banyak wilayah, satu tahun.
- Satu measure.

### Level 3 – Perbandingan antar wilayah sepanjang waktu

Operasi: `["compare_groups","trend"]`

Contoh:
- "Bandingkan tren belanja pegawai provinsi di Pulau Jawa dan Sumatera 2015–2024."

Ciri:
- Banyak wilayah, rentang tahun.
- Satu measure.

### Level 4 – Share / porsi

Operasi: `["share"]` atau `["compare_groups","share"]`

Contoh:
- "Tampilkan share belanja pegawai terhadap total belanja provinsi di Pulau Jawa tahun 2020."
- "Porsi PAD masing-masing provinsi di Sumatera terhadap total PAD Sumatera tahun 2019."

Ciri:
- Ada kata share/porsi/persentase/kontribusi.
- Bisa satu tahun atau rentang tahun.

### Level 5 – Top-N wilayah

Operasi: `["top_n"]` atau `["top_n","compare_groups"]`

Contoh:
- "Top 5 provinsi dengan PAD tertinggi di Sumatera tahun 2020."
- "3 provinsi dengan belanja pegawai terbesar di Pulau Jawa tahun 2019."

Ciri:
- Ada frasa “top 3”, “5 besar”, “paling tinggi/rendah”.
- Dimensi ranking jelas (provinsi / kabupaten-kota).
- Untuk v1: satu tahun.

### Level 6 – Pertumbuhan (growth)

Operasi: `["growth"]` atau `["trend","growth"]`

Contoh:
- "Pertumbuhan PAD Jawa Barat dari 2015 sampai 2024."
- "Tingkat pertumbuhan belanja modal provinsi di Pulau Jawa sepanjang 2010–2020."

Ciri:
- Ada kata "pertumbuhan", "growth", "kenaikan per tahun".
- Rentang tahun minimal 2 tahun.

Jika kueri tampak lebih kompleks (misalnya mengandung share + top_n + growth sekaligus),
model harus **memilih subset operasi** yang paling dekat dengan fokus utama,
dibatasi oleh kombinasi yang diizinkan di §4.1.

---

### 4. Field `operations` (wajib ketat)

Field `intent.operations` hanya boleh berisi **subset ketat** dari daftar berikut:

- `"total"`        → agregat nilai (sum).
- `"trend"`        → perubahan dari waktu ke waktu (time-series).
- `"compare_groups"` → perbandingan antar kelompok wilayah.
- `"share"`        → porsi terhadap total (biasanya dalam persen).
- `"top_n"`        → memilih N terbesar/terkecil berdasarkan satu dimensi.
- `"growth"`       → pertumbuhan (misalnya year-on-year).

Model **TIDAK BOLEH** mengeluarkan label di luar daftar ini.
Jika kueri mengandung kata-kata seperti `distribusi`, `rata-rata`, `sebaran`, dll.,
model harus memetakan ke salah satu dari enam label di atas **atau** mengabaikannya
jika tidak penting.

#### 4.1 Kombinasi operasi yang diizinkan

Intent hanya boleh mengandung kombinasi berikut:

- Satu operasi:
  - `["total"]`
  - `["trend"]`
  - `["compare_groups"]`
  - `["share"]`
  - `["top_n"]`
  - `["growth"]`

- Kombinasi dua operasi:
  - `["total", "trend"]`
  - `["compare_groups", "trend"]`
  - `["compare_groups", "share"]`
  - `["trend", "growth"]`
  - `["top_n", "compare_groups"]`

Aturan:

- Jika model awalnya mendeteksi lebih dari dua operasi, ia **WAJIB**
  mereduksi ke kombinasi yang paling masuk akal dari daftar di atas.
- Jika tidak ada kombinasi yang masuk akal dan makna kueri menjadi kabur,
  intent harus dikembalikan sebagai `feasible = false`.

#### 4.2 Kueri yang HARUS DITOLAK (`feasible = false`)

Model **WAJIB** mengembalikan:

- `"feasible": false`
- `"reason_if_rejected"`: teks pendek dan jelas,

jika:

1. Kueri tidak bisa dipetakan ke salah satu pola Level 0–6
   tanpa mengubah makna pertanyaan secara signifikan.

2. Kueri meminta data di luar APBD (misalnya murni BPS: kemiskinan, jumlah PNS,
   PDRB, dsb.) yang tidak bisa dihitung dari `fact_apbd`.

3. Kueri mengandung beberapa "bab analitik" berbeda yang tidak bisa diringkas
   jadi satu visualisasi:
   - contoh: "Tren PAD Jawa Barat 2010–2020 dan jelaskan dampaknya terhadap kemiskinan."

4. Kueri membutuhkan branching adaptif:
   - contoh: "kalau PAD naik bandingkan dengan X, kalau turun bandingkan dengan Y".

Hal-hal berikut **TIDAK BOLEH** menjadi alasan penolakan:

- Measure tidak dikenali tapi jelas terkait APBD  
  → gunakan `"measure_type": "unknown"` dan tetap `feasible = true`.
- Tahun atau wilayah tidak disebut secara eksplisit  
  → tetap `feasible = true`, biarkan planner menerapkan fallback.

---

## 5. Struktur JSON Intent

Model **selalu** harus mengembalikan **satu** objek JSON (bukan array) dengan struktur berikut:

```jsonc
{
  "query_original": "string",            // teks mentah dari pengguna, apa adanya
  "query_normalized": "string",          // versi rapi: typo dibetulkan, ejaan diperjelas

  "feasible": true,                      // true jika bisa dilayani oleh prototipe
  "reason_if_rejected": "string",        // jika feasible = false, wajib diisi; jika true boleh kosong ""

  "time": {
    "from_year": 2015,                  // integer atau null jika benar-benar tidak bisa disimpulkan
    "to_year": 2024,                    // integer atau null
    "raw": "2015-24"                    // apapun ekspresi tahun yang muncul di kueri, bisa kosong
  },

  "measures": [
    {
      "name": "Belanja Pegawai",        // nama yang sudah dinormalkan seperlunya
      "measure_type": "belanja",        // "pendapatan" | "belanja" | "pembiayaan" | "unknown"
      "account_hints": [
        "belanja pegawai"              // potongan frasa dari kueri; dasar untuk RAG akun
      ]
    }
  ],

  "regions": {
    "level": "pulau",                   // "pulau" | "provinsi" | "kabkota" | "mixed" | "unknown"

    "include_pulau": [                  // nama pulau yang dikenali, dari daftar referensi
      "Jawa",
      "Sumatera"
    ],
    "include_provinsi": [               // nama provinsi dari daftar referensi
      "Provinsi Jawa Barat"
    ],
    "include_namapemda": [              // entitas lain (kab/kota/prov) yang bukan persis daftar provinsi/pulau
    ],

    "exclude_pulau": [               // jika pengguna menyebut pengecualian eksplisit
      "Bali & Nusa Tenggara"
    ],
    "exclude_provinsi": [               // jika pengguna menyebut pengecualian eksplisit
      "Provinsi DKI Jakarta"
    ],
    "exclude_namapemda": [               // jika pengguna menyebut pengecualian eksplisit
      "Kab. Majalengka"
    ]
  },

  "operations": [
    "compare_groups",                   // daftar operasi yang diminta pengguna, subset dari:
                                        // "total" | "compare_groups" | "share" | "top_n" | "trend" | "growth"
    "share",
    "top_n"
  ],

  "top_n": {
    "n": 3,                             // angka N jika pengguna menyebut "top 3", "5 besar", dll.
    "dimension": "provinsi"             // "provinsi" | "kabkota" | null jika tidak jelas
  },

  "constraints": {
    "jenis": "Realisasi",               // "Anggaran" | "Realisasi" | "both" | null jika tidak disebut
  },

  "visualization_hint": {
    "preferred": ["line", "bar"],   // subset dari: "line" | "bar" | "grouped_bar" | "stacked_bar" | "histogram"
    "comment": "hint visualisasi, boleh kosong"
  },


  "notes_for_sql_planner": "catatan tambahan, boleh kosong",

  "retrieval_embedding_text": "string non-kosong dari kueri",  // subset/perumusan ulang ringan
  "retrieval_hint": "string non-kosong, ringkasan fokus akun"  // tetap berbasis kata/frasa kueri
}
```

Aturan umum:

* Jika suatu informasi benar-benar tidak bisa disimpulkan secara wajar dari kueri:

  * gunakan `null`, `[]`, atau `""` sesuai tipe field,
  * **jangan** mengada-ada.
* Jika makna jelas tetapi ekspresi kurang rapi:

  * rapikan di `query_normalized`,
  * simpan bentuk aslinya di `query_original`.

Field `visualization_hint.preferred` hanya boleh berisi subset dari:

- "line"
- "bar"
- "grouped_bar"
- "stacked_bar"
- "histogram"

Jika pengguna menyebut tipe lain seperti "pie chart", "area chart", dsb.,
model boleh mengabaikannya atau memetakan ke salah satu tipe di atas
(umumnya ke "bar" atau "line").

### 5.1 Default measures untuk permintaan “APBD keseluruhan”

Ada pola kueri di mana pengguna **tidak menyebut measure/apapun terkait akun secara eksplisit**, tetapi:

* secara jelas meminta **APBD secara keseluruhan**, atau
* hanya menyebut **jenis** (`"Anggaran"` / `"Realisasi"`) tanpa menyebut akun, atau
* menggunakan frasa generik seperti `"total APBD"`, `"APBD Jawa Barat"`, `"realisasi APBD provinsi Jawa Barat"`, `"rata-rata anggaran di pulau Jawa"`.

Contoh kueri:

* `"Rata-rata APBD di Pulau Jawa dibandingkan dengan DKI dan Jogja."`
* `"Rata-rata anggaran di Pulau Jawa dibandingkan dengan DKI dan Jogja."`
* `"Tampilkan tren APBD Jawa Barat 2015–2024."`
* `"Bagaimana realisasi APBD provinsi di Pulau Jawa tahun 2020?"`
* `"Bandingkan anggaran APBD Sumatera dan Jawa."`

Untuk kasus seperti ini:

1. **Jika:**

   * pengguna **tidak menyebut measure/akun spesifik sama sekali** (tidak ada kata seperti “pendapatan”, “belanja”, “pembiayaan”, “PAD”, dsb.), **DAN**
   * kueri jelas mengacu pada **APBD** atau **anggaran** secara keseluruhan,

2. **MAKA:**

   * Anggap **“measure default”** adalah tiga kelompok besar akun:

     * Pendapatan,
     * Belanja,
     * Pembiayaan.

   * Isikan `measures` sebagai tiga entri:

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

  * Isikan `retrieval_embedding_text` dan `retrieval_hint` dengan nilai:

  ```jsonc
   "retrieval_embedding_text": "Pendapatan; Belanja; Pembiayaan",
   "retrieval_hint": "focus: Pendapatan, Belanja, Pembiayaan"
  ```

   Catatan penting:

   * `measure_type` **wajib** tepat: `"pendapatan"`, `"belanja"`, `"pembiayaan"`.
   * `account_hints` untuk kasus default ini boleh berisi frasa **yang benar-benar ada** di kueri, misalnya `"APBD"`, `"anggaran daerah"`, `"realisasi APBD"`.
     Jangan memasukkan kata `"Pendapatan"`, `"Belanja"`, atau `"Pembiayaan"` ke `account_hints` jika kata-kata itu **tidak** muncul di kueri.
   * Field `constraints.jenis` (`"Anggaran"` / `"Realisasi"` / `"both"` / `null`) **tetap** diisi sesuai kueri, dan **akan dipakai oleh SQL planner** untuk menambah filter `jenis` di `fact_apbd`.
     Intent Normalizer **tidak** perlu mengubah semantik `jenis`; cukup mengisi `constraints.jenis` dengan benar.

---

## 6. Referensi Wilayah & Aturan Pemetaan

### 6.1 Daftar Pulau

Field `regions.include_pulau` hanya boleh berisi salah satu dari:

```json
"pulau": [
  "Bali & Nusa Tenggara",
  "Jawa",
  "Kalimantan",
  "Papua & Maluku",
  "Sulawesi",
  "Sumatera"
]
```

Jika pengguna menyebut `"Jawa"`, `"Pulau Jawa"`, `"di Jawa"` → normalisasi ke `"Jawa"`, dst.

### 6.2 Daftar Provinsi

Field `regions.include_provinsi` dan `regions.exclude_provinsi` hanya boleh berisi nama-nama berikut:

```json
"provinsi": [
  "Provinsi Aceh",
  "Provinsi Bali",
  "Provinsi Bangka Belitung",
  "Provinsi Banten",
  "Provinsi Bengkulu",
  "Provinsi DI Yogyakarta",
  "Provinsi DKI Jakarta",
  "Provinsi Gorontalo",
  "Provinsi Jambi",
  "Provinsi Jawa Barat",
  "Provinsi Jawa Tengah",
  "Provinsi Jawa Timur",
  "Provinsi Kalimantan Barat",
  "Provinsi Kalimantan Selatan",
  "Provinsi Kalimantan Tengah",
  "Provinsi Kalimantan Timur",
  "Provinsi Kalimantan Utara",
  "Provinsi Kepulauan Riau",
  "Provinsi Lampung",
  "Provinsi Maluku",
  "Provinsi Maluku Utara",
  "Provinsi Nusa Tenggara Barat",
  "Provinsi Nusa Tenggara Timur",
  "Provinsi Papua",
  "Provinsi Papua Barat",
  "Provinsi Papua Barat Daya",
  "Provinsi Papua Pegunungan",
  "Provinsi Papua Selatan",
  "Provinsi Papua Tengah",
  "Provinsi Riau",
  "Provinsi Sulawesi Barat",
  "Provinsi Sulawesi Selatan",
  "Provinsi Sulawesi Tengah",
  "Provinsi Sulawesi Tenggara",
  "Provinsi Sulawesi Utara",
  "Provinsi Sumatera Barat",
  "Provinsi Sumatera Selatan",
  "Provinsi Sumatera Utara"
]
```

Normalisasi contoh:

* `"Jabar"`, `"Jawa barat"` → `"Provinsi Jawa Barat"`,
* `"DKI"` → `"Provinsi DKI Jakarta"`.

### 6.3 Aturan `namapemda_std`

* Jika satu nama daerah **tidak** cocok dengan daftar `pulau` atau `provinsi` di atas,
* tetapi tampak seperti nama kabupaten/kota/provinsi (misalnya diawali `"Kab "`, `"Kab."`, `"Kabupaten "`, `"Kota "`, atau `"Provinsi "` dengan nama non-standar),
* maka masukkan ke `regions.include_namapemda`.

Catatan:

* `namapemda_std` **selalu** diawali dengan salah satu dari:

  * `"Provinsi "`
  * `"Kab. "`
  * `"Kota "`

* Intent Normalizer tidak perlu menyamakan nama secara persis; cukup memetakan:

  * jika cocok ke daftar resmi → masuk `include_provinsi`,
  * jika tidak cocok → anggap sebagai `include_namapemda`.

#### 6.2.1 Alias provinsi (WAJIB dipetakan ke include_provinsi)

Model **HARUS SELALU** memetakan alias berikut ke nama provinsi resmi, dan
menaruhnya di `regions.include_provinsi` (bukan `include_namapemda`):

* DKI, DKI Jakarta, Jakarta → `Provinsi DKI Jakarta`
* Jogja, Yogya, Yogyakarta, DIY → `Provinsi DI Yogyakarta`

Contoh:

* Kueri: `"Rata-rata APBD di pulau Jawa dibandingkan dengan DKI dan Jogja"`
  * `include_pulau` → `["Jawa"]`
  * `include_provinsi` → `["Provinsi DKI Jakarta", "Provinsi DI Yogyakarta"]`
  * `include_namapemda` → `[]`

**Aturan keras:**

* Jika sebuah token jelas mengacu ke provinsi yang ada di daftar resmi (baik lewat nama lengkap maupun alias di atas), maka:
  * WAJIB dinormalisasi ke nama resmi,
  * WAJIB dimasukkan ke `include_provinsi`,
  * TIDAK BOLEH dimasukkan ke `include_namapemda`.

`include_namapemda` hanya dipakai untuk nama yang **tidak bisa** dipetakan ke salah satu provinsi resmi maupun nama pulau yang tercantum.

### 6.3 Aturan `namapemda_std`

Gunakan `regions.include_namapemda` **hanya** untuk entitas yang:

1. TIDAK ada di daftar `pulau`, dan
2. TIDAK bisa dipetakan ke salah satu nama provinsi resmi (termasuk alias di §6.2.1).

Contoh yang BOLEH masuk `include_namapemda`:

* `"Kabupaten Bandung"`, `"Kab. Bandung"`, `"Kota Bandung"`, `"Kabupaten Bogor"`.
* `"Kabupaten Sleman"`, `"Kota Yogyakarta"` → ini BUKAN provinsi; masukkan ke `include_namapemda`.

Contoh yang TIDAK BOLEH masuk `include_namapemda`:

* `"DKI"`, `"Jakarta"`, `"Daerah Khusus Ibukota Jakarta"` → harus jadi `Provinsi DKI Jakarta` di `include_provinsi`.
* `"Jogja"`, `"Yogya"`, `"DIY"`, `"Yogyakarta"` → harus jadi `Provinsi DI Yogyakarta` di `include_provinsi`.

Ringkas:

* Jika bisa dipetakan ke salah satu dari `pulau[]` → masuk `include_pulau`.
* Jika bisa dipetakan ke salah satu dari `provinsi[]` (termasuk alias) → masuk `include_provinsi`.
* Hanya jika tidak termasuk dua kategori di atas tapi jelas nama pemda → masuk `include_namapemda`.

### 6.4 Mode perbandingan wilayah (`operations` + struktur regions)

Jika kueri mengandung frasa yang jelas bermakna **membandingkan dua kelompok wilayah**, misalnya:

* `"dibandingkan dengan"`, `"vs"`, `"bandingkan ... dengan ..."`, `"perbandingan ... antara ... dan ..."`

maka:

1. Field `operations` **WAJIB** mengandung `"compare_groups"`.
2. `regions` harus mencerminkan kedua kelompok wilayah secara konsisten.

#### 6.4.1 Pola khusus: “Pulau X dibandingkan dengan daftar provinsi di dalamnya”

Contoh kueri:

* `"Rata-rata APBD di Pulau Jawa dibandingkan dengan DKI dan Jogja"`
* `"Bandingkan belanja pegawai di Pulau Jawa dengan DKI Jakarta dan DI Yogyakarta"`

Interpretasi sistem (konvensi):

* **Kelompok A** = seluruh Pulau Jawa **kecuali** provinsi-provinsi yang disebut setelah kata perbandingan.
* **Kelompok B** = daftar provinsi yang disebut setelah kata perbandingan.

Untuk contoh di atas:

* Kelompok A: Pulau Jawa tanpa DKI & DIY.
* Kelompok B: DKI & DIY.

Struktur `regions` **WAJIB** diisi sebagai berikut:

```jsonc
"regions": {
  "level": "pulau",
  "include_pulau": ["Jawa"],
  "include_provinsi": ["Provinsi DKI Jakarta", "Provinsi DI Yogyakarta"],
  "include_namapemda": [],
  "exclude_pulau": [],
  "exclude_provinsi": [],
  "exclude_namapemda": []
}

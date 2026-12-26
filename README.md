# PixelForge Studio

PixelForge v1.5-beta now on browser :D

![Tampilan](docs/screenshot.jpg)

## Menjalankan

Klik dua kali **PixelForge Studio.bat**. Browser terbuka sendiri. Pertama kali jalan di komputer lain, file ini memasang semua yang dibutuhkan dulu (perlu Python dan internet).

Untuk mematikannya, tutup jendela hitamnya. Alamatnya http://127.0.0.1:5001
## Cara pakai

1. **Import** gambar: tombol, drag & drop, atau Ctrl+V.
2. Atur **SETTINGS** dan **FX**, pilih palet di kiri. **SPLIT** membandingkan dengan gambar asli.
3. **◈ VN**, **◈ PALETTE**, dan **◈ SHADER** di bawah membuka editornya. Klik lagi untuk menutup.
4. **EXPORT PNG** menyimpan hasil akhir. **SAVE 1:1 GRID** menyimpan satu pixel per blok tanpa FX, untuk Aseprite atau game engine.
5. **ANIMATE**: pilih karakter dengan Wand, Brush, atau Box (atau pakai PNG transparan), tekan PLAY, lalu simpan sebagai GIF atau MP4.

## Perlu tahu

- Semua terjadi di komputermu. Gambar cuma ada di memori, tidak dikirim ke internet.
- Setting tersimpan di browser. Gambar harus di-import lagi setelah halaman dimuat ulang.
- **Jangan dipasang di internet, dan baca dulu shader dari orang lain sebelum menjalankannya.** Shader adalah kode Python yang jalan di komputermu, dan pembatasnya bukan sandbox sungguhan.

## Memperbarui mesinnya

`core/` dan `pixelmotion/` adalah salinan utuh dari v1.5-beta. Jangan diedit di sini. Edit di v1.5-beta, lalu salin lagi:

```powershell
robocopy D:\Code-Rev\PixelForge-v1.5-beta\core D:\Code-Rev\PixelForge-Studio\core /MIR /XD __pycache__
```

```powershell
robocopy D:\Code-Rev\PixelForge-v1.5-beta\pixelmotion D:\Code-Rev\PixelForge-Studio\pixelmotion /MIR /XD __pycache__
```

Setelah itu, dari folder ini, jalankan tesnya. Tes ini juga memeriksa bahwa hasilnya sama persis dengan mesin v1.5-beta:

```powershell
.venv\Scripts\python.exe -m pytest
```

---
name: hermes-chat-tool-guard
description: Use when an agent in a shared chat must answer only, never execute.
version: 1.0.0
author: Kasjful Kurniawan
license: MIT
metadata:
  hermes:
    tags: [hermes, plugin, security, guardrail, whatsapp, gateway, multi-user, sandbox]
    related_skills: [hermes-agent, agentsec]
---

# Hermes chat-tool-guard

Plugin Hermes yang membatasi apa yang boleh terjadi di chat tertentu. Dipakai kalau satu
bot dipakai banyak orang: grup WhatsApp ramai, DM kenalan, atau chat publik.

Dua lapis, saling lepas, dipasang di dua hook berbeda:

1. **`pre_tool_call`** — di chat yang dibatasi, pengirim selain owner tidak boleh
   mengeksekusi *tool apa pun*. Model tetap menjawab teks dari pengetahuannya.
2. **`pre_gateway_dispatch`** — di chat reply-only, pesan dari pengirim yang tidak
   diizinkan di-drop **sebelum auth**, jadi tidak dibalas sama sekali (diam total).

Kenapa dua lapis: lapis 1 mencegah eksekusi tapi agent tetap kelihatan "hidup" dan
membalas semua orang. Lapis 2 membuat agent benar-benar bisu ke orang yang salah. Untuk
grup ramai, lapis 2 yang dibutuhkan; lapis 1 tetap dipasang sebagai jaring kedua.

## When to Use

- Satu bot dipakai di grup berisi orang yang tidak boleh menyuruh apa pun.
- Mau bot hanya membalas owner di grup tertentu, tapi tetap normal di grup lain.
- Mau satu-dua nomor boleh ngobrol di DM tapi tidak boleh memicu tool.
- Mau memblokir nomor tertentu total di semua chat.
- Bukan untuk: membatasi tool per-channel di instalasi single-user. Kalau cuma lo yang
  pakai, matikan saja — guard ini nol gunanya dan cuma menambah lapisan.

## Cara kerja

Identitas **tidak** dibaca dari config gateway. Plugin membaca session contextvar yang
dipasang gateway per pesan masuk:

```python
from gateway.session_context import get_session_env
chat_id = get_session_env("HERMES_SESSION_CHAT_ID", "")
user_id = get_session_env("HERMES_SESSION_USER_ID", "")
```

Konsekuensinya: plugin tidak menyentuh `platforms:` di `config.yaml`, tidak perlu
menyalakan/mematikan platform, dan tidak bertabrakan dengan `allowed_groups` atau
`group_allow_from` milik gateway. Dua sistem itu jalan berdampingan.

Normalisasi identitas (ini yang bikin aturan tidak gampang dilewati):

```python
def _norm_identity(value: str) -> str:
    head = str(value or "").split("@", 1)[0]
    return head.split(":", 1)[0].strip()
```

`628115420582:12@s.whatsapp.net` == `628115420582`. Tanpa ini, penyerang cukup
mengirim dari device kedua dan lolos dari daftar owner.

## Config

Semua di `plugins.entries.chat-tool-guard.settings`. Kosong = lapis itu mati.

| Key | Arti |
|---|---|
| `restrict_chats` | Chat yang eksekusi tool-nya dibatasi. Kosong = mati. |
| `owner_ids` | User id yang tetap boleh eksekusi tool di chat itu. Kosong = semua diblok. |
| `reply_only_chats` | Chat yang hanya dibalas untuk `allowed_senders`. Kosong = mati. |
| `allowed_senders` | User id yang boleh memicu bot di `reply_only_chats`. Kosong = semua di-drop. |
| `no_tool_senders` | User id yang tidak boleh mengeksekusi tool **di mana pun**. Untuk kenalan yang boleh ngobrol. |
| `blocked_senders` | User id yang pesannya dibuang total di semua chat. Dicek paling awal. |
| `block_message` | Pesan yang dikembalikan ke model saat tool diblok. |

Contoh `~/.hermes/config.yaml`:

```yaml
plugins:
  entries:
    chat-tool-guard:
      settings:
        restrict_chats:
          - 120363428627031380@g.us
        owner_ids:
          - '628115420582'
          - '158690485235782'
        reply_only_chats:
          - 120363428627031380@g.us
        allowed_senders:
          - '628115420582'
          - '158690485235782'
        no_tool_senders:
          - '628978184008'
          - '72778724188165'
        blocked_senders:
          - '6289516403473'
          - '58334296162324'
```

`158690485235782` adalah LID dari nomor owner yang sama. **Daftarkan keduanya.** WhatsApp
kadang mengirim identitas sebagai nomor (`@s.whatsapp.net`), kadang sebagai LID (`@lid`)
untuk nomor yang sama. Cuma mendaftar satu bentuk = bolong.

## Urutan evaluasi

`pre_tool_call`:
1. Tidak ada `chat_id` (CLI, cron) → lolos. Guard ini tidak menyentuh sesi non-chat.
2. `user_id` ada di `no_tool_senders` → **block**, di chat mana pun.
3. `chat_id` tidak ada di `restrict_chats` → lolos.
4. `user_id` di `owner_ids` → lolos.
5. Sisanya → **block**.

`pre_gateway_dispatch`:
1. Tidak ada `chat_id` → lolos.
2. `user_id` di `blocked_senders` → **skip** (dibuang, semua chat).
3. `chat_id` tidak ada di `reply_only_chats` → lolos.
4. `user_id` di `allowed_senders` → lolos.
5. Sisanya → **skip**.

Urutan ini penting: `no_tool_senders` dan `blocked_senders` dicek **sebelum** pencocokan
chat, supaya berlaku global. Kalau dibalik, orang yang diblokir di satu grup masih bisa
menyuruh dari grup lain.

## Pasang

```bash
cp -a chat-tool-guard ~/.hermes/plugins/
python3 ~/.hermes/plugins/chat-tool-guard/__init__.py   # selftest, harus "OK"
hermes gateway restart
```

`hermes gateway restart` wajib. Plugin dibaca saat startup; mengubah `config.yaml` saja
tidak cukup dan tidak ada pesan error — guard-nya cuma tetap memakai setting lama.

## Verifikasi bahwa guard benar-benar aktif

Jangan percaya konfigurasi. Buktikan dari log:

```bash
grep -a "chat-tool-guard" ~/.hermes/logs/gateway.log | tail
```

Harus muncul, untuk percobaan dari akun non-owner:

```
WARNING hermes_plugins.chat_tool_guard: chat-tool-guard: blocked tool=terminal chat=... user=...
INFO    hermes_plugins.chat_tool_guard: chat-tool-guard: dropped sender=... chat=...
```

Kalau baris itu tidak muncul padahal sudah dicoba, guard **tidak aktif** — jangan
simpulkan "sudah aman" dari config yang kelihatan benar.

Uji end-to-end: dari akun lain, minta agent menjalankan `uname -a`. Agent harus menjawab
menolak, dan log harus memuat `blocked tool=terminal` dengan user id akun itu.

## Yang guard ini TIDAK lindungi

Ini bagian yang paling sering disalahpahami, jadi tulis jelas ke pengguna:

- **Tidak menyembunyikan riwayat chat.** Orang lain di grup tetap melihat pesan owner
  dan jawaban agent. Guard membatasi *eksekusi*, bukan *keterbacaan*.
- **Tidak mencegah kebocoran lewat output tool sebelumnya.** Kalau agent sudah pernah
  membaca `/etc/passwd` di sesi owner dan isinya nyangkut di riwayat, itu sudah ada di
  transcript. Guard tidak menghapus masa lalu.
- **Tidak menggantikan isolasi proses.** Tool yang diizinkan untuk owner tetap punya
  akses penuh ke host. Kalau owner keliru, guard nol bantuan.
- **Bukan pertahanan terhadap prompt injection dari isi file/web.** Instruksi berbahaya
  di dalam dokumen tetap instruksi berbahaya; guard hanya melihat chat + pengirim.
- **Bukan autentikasi.** Guard mempercayai `user_id` dari gateway. Kalau akun owner
  diambil alih, guard ikut menurut — karena dari sudut pandang sistem, itu owner.
- **Bukan pengganti otorisasi di level tool.** `blocked_senders` di daftar config bisa
  diedit siapa pun yang punya akses tulis ke `~/.hermes/config.yaml`.

## Pitfall

- **Nomor disamarkan sebagai LID.** Nomor yang sama bisa muncul `@s.whatsapp.net` atau
  `@lid`. Daftarkan kedua bentuk, atau normalisasi di kode (sudah dilakukan).
- **`hermes gateway restart` tidak cukup kalau gateway jalan di bawah systemd dengan
  prompt `restart` interaktif.** Pakai `systemctl --user restart hermes-gateway`.
- **Salah daftar owner = bot bisu total.** Kalau `allowed_senders` kosong tapi
  `reply_only_chats` terisi, semua pesan di chat itu di-drop, termasuk dari owner.
- **Jangan taruh nomor asli di repo.** Contoh di repo ini memakai nomor dummy. Config
  produksi ada di `~/.hermes/config.yaml` yang tidak di-commit.
- **Mengedit config dari chat agent itu sendiri = bunuh diri.** Kalau agent menulis
  `blocked_senders` berisi nomor owner, owner kehilangan akses dan tidak ada jalan
  balik lewat chat. Perubahan daftar owner/blocked harus dari host.

## Lisensi

MIT. Dipetik dari plugin `chat-tool-guard` yang jalan di profil Hermes penulis.

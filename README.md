# hermes-chat-tool-guard

Plugin [Hermes Agent](https://github.com/NousResearch/hermes-agent) yang membatasi apa yang
boleh terjadi di chat tertentu. Untuk satu bot yang dipakai banyak orang: grup WhatsApp
ramai, DM kenalan, chat publik.

Dua lapis, saling lepas:

1. **`pre_tool_call`** — di chat yang dibatasi, pengirim selain owner tidak boleh
   mengeksekusi tool apa pun. Model tetap menjawab teks.
2. **`pre_gateway_dispatch`** — di chat reply-only, pesan dari pengirim yang tidak
   diizinkan di-drop **sebelum auth**. Tidak dibalas sama sekali.

## Kenapa ada

Satu nomor bot dipakai di grup berisi 70+ orang. Pertanyaan yang muncul terus: "kok bot-nya
nggak bisa disuruh?". Jawabannya bukan karena bot-nya bodoh, tapi karena ada yang membatasi
— dan pembatasnya sengaja dipasang di dua titik berbeda supaya tidak cukup dilewati dengan
satu trik.

## Cara kerja

Identitas dibaca dari session contextvar yang dipasang gateway per pesan masuk, **bukan**
dari `platforms:` di `config.yaml`:

```python
from gateway.session_context import get_session_env
chat_id = get_session_env("HERMES_SESSION_CHAT_ID", "")
user_id = get_session_env("HERMES_SESSION_USER_ID", "")
```

Konsekuensi: tidak menyentuh config gateway, tidak bertabrakan dengan `allowed_groups` atau
`group_allow_from`. Dua sistem jalan berdampingan.

Normalisasi identitas membuang suffix device dan domain:

```python
628115420582:12@s.whatsapp.net  →  628115420582
```

Tanpa ini, orang cukup mengirim dari device kedua untuk lolos dari daftar owner.

## Config

Semua di `plugins.entries.chat-tool-guard.settings`. Kosong = lapis itu mati.

- `restrict_chats` — chat yang eksekusi tool-nya dibatasi. Kosong = mati.
- `owner_ids` — user id yang tetap boleh eksekusi tool di chat itu. Kosong = semua diblok.
- `reply_only_chats` — chat yang hanya dibalas untuk `allowed_senders`. Kosong = mati.
- `allowed_senders` — user id yang boleh memicu bot di `reply_only_chats`. Kosong = semua di-drop.
- `no_tool_senders` — user id yang tidak boleh mengeksekusi tool **di mana pun**. Untuk
  kenalan yang boleh ngobrol tapi tidak boleh menyuruh.
- `blocked_senders` — user id yang pesannya dibuang total di semua chat. Dicek paling awal.
- `block_message` — pesan yang dikembalikan ke model saat tool diblok.

```yaml
plugins:
  entries:
    chat-tool-guard:
      settings:
        restrict_chats:
          - 100000000000000001@g.us
        owner_ids:
          - '628111000001'
          - '158690485235782'
        reply_only_chats:
          - 100000000000000001@g.us
        allowed_senders:
          - '628111000001'
          - '158690485235782'
        no_tool_senders:
          - '628999000002'
        blocked_senders:
          - '628999000003'
```

**Daftarkan nomor DAN LID-nya.** WhatsApp kadang mengirim identitas sebagai nomor
(`@s.whatsapp.net`), kadang sebagai LID (`@lid`) untuk orang yang sama. Satu bentuk saja =
bolong.

## Pasang

```bash
cp -a chat-tool-guard ~/.hermes/plugins/
python3 ~/.hermes/plugins/chat-tool-guard/__init__.py   # selftest, harus "OK"
systemctl --user restart hermes-gateway
```

## Verifikasi

Jangan percaya konfigurasi. Buktikan dari log:

```bash
grep -a "chat-tool-guard" ~/.hermes/logs/gateway.log | tail
```

Harus muncul untuk percobaan dari akun non-owner:

```
WARNING hermes_plugins.chat_tool_guard: chat-tool-guard: blocked tool=terminal chat=... user=...
INFO    hermes_plugins.chat_tool_guard: chat-tool-guard: dropped sender=... chat=...
```

Kalau baris itu tidak muncul padahal sudah dicoba, guard **tidak aktif**. Jangan simpulkan
"sudah aman" dari config yang kelihatan benar.

## Yang guard ini TIDAK lindungi

- **Tidak menyembunyikan riwayat chat.** Orang lain di grup tetap melihat pesan owner dan
  jawaban agent. Guard membatasi *eksekusi*, bukan *keterbacaan*.
- **Tidak mencegah kebocoran lewat output tool sebelumnya.** Kalau agent sudah pernah
  membaca file sensitif di sesi owner, isinya sudah ada di transcript. Guard tidak
  menghapus masa lalu.
- **Tidak menggantikan isolasi proses.** Tool untuk owner tetap punya akses penuh ke host.
- **Bukan pertahanan terhadap prompt injection** dari isi file/web. Guard hanya melihat
  chat + pengirim.
- **Bukan autentikasi.** Guard mempercayai `user_id` dari gateway. Kalau akun owner diambil
  alih, guard ikut menurut — dari sudut pandang sistem, itu owner.
- **Bukan pengganti otorisasi level tool.** Siapa pun yang bisa menulis
  `~/.hermes/config.yaml` bisa mengubah daftar ini.

## Pitfall

- Nomor yang sama bisa muncul sebagai `@s.whatsapp.net` atau `@lid`. Daftarkan keduanya.
- `hermes gateway restart` saja kadang tidak cukup kalau gateway di bawah systemd —
  pakai `systemctl --user restart hermes-gateway`.
- `allowed_senders` kosong + `reply_only_chats` terisi = bot bisu total, termasuk ke owner.
- **Jangan pernah mengedit daftar owner/blocked dari chat agent itu sendiri.** Kalau agent
  menulis nomor owner ke `blocked_senders`, owner kehilangan akses dan tidak ada jalan
  balik lewat chat. Perubahan harus dari host.

## Selftest

```bash
python3 plugin/chat-tool-guard/__init__.py
```

18 kasus, harus `OK`. Test memakai nomor dan JID dummy.

## Lisensi

MIT.

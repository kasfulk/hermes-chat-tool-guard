"""chat-tool-guard — batasi apa yang boleh terjadi di chat tertentu.

Dua lapis, keduanya opsional dan saling lepas:

1. ``pre_tool_call`` — chat di ``restrict_chats``: pengirim selain ``owner_ids`` tidak boleh
   mengeksekusi tool apa pun. Model tetap boleh menjawab teks.
2. ``pre_gateway_dispatch`` — chat di ``reply_only_chats``: pesan dari pengirim selain
   ``allowed_senders`` di-drop sebelum auth, jadi tidak dibalas sama sekali (diam total).

Chat & pengirim dibaca dari session contextvar (``gateway/session_context.py``), yang
dipasang gateway per pesan masuk — jadi tidak perlu menyentuh config gateway.

Config (``plugins.entries.chat-tool-guard.settings``):

- ``restrict_chats``   list JID/chat id yang eksekusi tool-nya dibatasi. Kosong = mati.
- ``owner_ids``        user id yang tetap boleh mengeksekusi tool di chat itu
                       (``@s.whatsapp.net`` atau LID ``@lid``). Kosong = semua diblok.
- ``reply_only_chats`` list JID/chat id yang hanya boleh dibalas untuk ``allowed_senders``.
                       Kosong = mati.
- ``allowed_senders``  user id yang boleh dipicu di ``reply_only_chats``. Kosong = semua
                       pesan di chat itu di-drop.
- ``no_tool_senders``  user id yang TIDAK boleh mengeksekusi tool di mana pun (chat apa pun).
                       Untuk kenalan yang boleh ngobrol tapi tidak boleh menyuruh apa pun.
- ``blocked_senders``  user id yang pesannya DIBUANG TOTAL di semua chat (DM & grup).
                       Dicek paling awal, sebelum aturan lain.
- ``block_message``    pesan yang dikembalikan ke model saat tool diblok (opsional).
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_DEFAULTS: dict[str, object] = {
    "restrict_chats": [],
    "owner_ids": [],
    "reply_only_chats": [],
    "allowed_senders": [],
    "no_tool_senders": [],
    "blocked_senders": [],
    "block_message": "",
}

_DEFAULT_BLOCK_MESSAGE = (
    "DIBLOKIR chat-tool-guard: di chat ini kamu hanya boleh menjawab dengan teks. "
    "Pengirimnya bukan owner, jadi tidak ada tool yang boleh dieksekusi. "
    "Jawab pertanyaannya langsung dari pengetahuanmu, dan kalau butuh data yang harus "
    "diambil/dijalankan, jelaskan bahwa itu harus diminta owner."
)


def _cfg(ctx, key: str):
    try:
        value = ctx.get_config(key, _DEFAULTS[key])
    except Exception:
        value = _DEFAULTS[key]
    return _DEFAULTS[key] if value is None else value


def _as_list(value) -> list[str]:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _norm_identity(value: str) -> str:
    """Buang suffix device + ``@...`` supaya ``628115420582:12@s.whatsapp.net`` == ``628115420582``."""
    head = str(value or "").split("@", 1)[0]
    return head.split(":", 1)[0].strip()


def _session_values() -> tuple[str, str]:
    """(chat_id, user_id) dari session contextvar; fallback env untuk CLI."""
    try:
        from gateway.session_context import get_session_env

        return (
            str(get_session_env("HERMES_SESSION_CHAT_ID", "") or ""),
            str(get_session_env("HERMES_SESSION_USER_ID", "") or ""),
        )
    except Exception:
        import os

        return (
            os.environ.get("HERMES_SESSION_CHAT_ID", ""),
            os.environ.get("HERMES_SESSION_USER_ID", ""),
        )


def _is_owner(user_id: str, owner_ids: set[str]) -> bool:
    if not owner_ids:
        return False
    norm = _norm_identity(user_id)
    if not norm:
        return False
    return any(norm == _norm_identity(o) for o in owner_ids)


def _selftest() -> int:
    """Uji handler tanpa gateway. ``python3 __init__.py``."""
    from types import SimpleNamespace

    class _Ctx:
        def __init__(self, settings):
            self.settings, self.hooks = settings, {}

        def get_config(self, key, default=None):
            return self.settings.get(key, default)

        def register_hook(self, name, callback):
            self.hooks[name] = callback

    group = "100000000000000001@g.us"
    other = "100000000000000002@g.us"
    owner_a, owner_lid = "628111000001", "158690485235782"
    guest = "628999000002"
    guest_lid = "72778724188165"
    stranger = "628999000009"   # bukan owner, bukan tamu terdaftar, bukan diblokir
    blocked_a, blocked_lid = "628999000003", "58334296162324"

    ctx = _Ctx({
        "restrict_chats": [group],
        "owner_ids": [owner_a, owner_lid],
        "reply_only_chats": [group],
        "allowed_senders": [owner_a, owner_lid],
        "no_tool_senders": [guest, guest_lid],
        "blocked_senders": [blocked_a, blocked_lid],
    })
    register(ctx)
    tool_guard = ctx.hooks["pre_tool_call"]
    sender_guard = ctx.hooks["pre_gateway_dispatch"]

    failed = 0
    import gateway.session_context as sc

    tool_cases = [
        ("tool: bukan owner", group, f"{guest}@s.whatsapp.net", "block"),
        ("tool: owner nomor", group, f"{owner_a}@s.whatsapp.net", None),
        ("tool: owner + device suffix", group, f"{owner_a}:12@s.whatsapp.net", None),
        ("tool: grup lain, bukan owner", other, f"{stranger}@s.whatsapp.net", None),
        ("tool: owner via LID", group, f"{owner_lid}@lid", None),
        ("tool: tamu DM (nomor)", f"{guest}@s.whatsapp.net", f"{guest}@s.whatsapp.net", "block"),
        ("tool: tamu DM (LID)", f"{guest_lid}@lid", f"{guest_lid}@lid", "block"),
        ("tool: tamu di grup", group, f"{guest}@s.whatsapp.net", "block"),
        ("tool: owner di DM", f"{owner_a}@s.whatsapp.net", f"{owner_a}@s.whatsapp.net", None),
    ]
    for label, chat, user, expected in tool_cases:
        tokens = sc.set_session_vars(chat_id=chat, user_id=user)
        try:
            result = tool_guard(tool_name="terminal", args={"command": "ls"})
        finally:
            sc.clear_session_vars(tokens)
        action = result.get("action") if isinstance(result, dict) else None
        ok = action == expected
        failed += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}  {label:32s} expected={expected!r} got={action!r}")

    def _event(chat, user):
        return SimpleNamespace(source=SimpleNamespace(chat_id=chat, user_id=user),
                               text="halo", internal=False, metadata={})

    sender_cases = [
        ("sender: bukan owner", group, f"{guest}@s.whatsapp.net", "skip"),
        ("sender: owner nomor", group, f"{owner_a}@s.whatsapp.net", None),
        ("sender: owner via LID", group, f"{owner_lid}@lid", None),
        ("sender: grup lain, bukan owner", other, f"{guest}@s.whatsapp.net", None),
        ("sender: chat tanpa source", "", "", None),
        ("sender: diblokir (nomor)", group, f"{blocked_a}@s.whatsapp.net", "skip"),
        ("sender: diblokir (LID)", group, f"{blocked_lid}@lid", "skip"),
        ("sender: diblokir di DM", f"{blocked_a}@s.whatsapp.net",
         f"{blocked_a}@s.whatsapp.net", "skip"),
        ("sender: diblokir di grup lain", other, f"{blocked_a}@s.whatsapp.net", "skip"),
    ]
    for label, chat, user, expected in sender_cases:
        result = sender_guard(event=_event(chat, user))
        action = result.get("action") if isinstance(result, dict) else None
        ok = action == expected
        failed += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}  {label:32s} expected={expected!r} got={action!r}")

    print("OK" if not failed else f"{failed} kasus gagal")
    return 1 if failed else 0


def register(ctx) -> None:
    def _guard(tool_name: str = "", args=None, **_kwargs):
        chat_id, user_id = _session_values()
        if not chat_id.strip():
            return None

        message = str(_cfg(ctx, "block_message") or "").strip() or _DEFAULT_BLOCK_MESSAGE

        # Lapis 0: nomor yang dilarang menyuruh apa pun, di chat mana pun.
        no_tool = set(_as_list(_cfg(ctx, "no_tool_senders")))
        if _is_owner(user_id, no_tool):
            logger.warning(
                "chat-tool-guard: blocked tool=%s chat=%s user=%s (no_tool_senders)",
                tool_name, chat_id, user_id,
            )
            return {"action": "block", "message": message}

        restrict = {c.strip() for c in _as_list(_cfg(ctx, "restrict_chats"))}
        if not restrict or chat_id.strip() not in restrict:
            return None

        owner_ids = set(_as_list(_cfg(ctx, "owner_ids")))
        if _is_owner(user_id, owner_ids):
            return None

        logger.warning(
            "chat-tool-guard: blocked tool=%s chat=%s user=%s", tool_name, chat_id, user_id
        )
        return {"action": "block", "message": message}

    def _sender_guard(event=None, **_kwargs):
        """Drop pesan di ``reply_only_chats`` dari pengirim yang tidak diizinkan.

        Return ``{"action": "skip"}`` = tidak dibalas sama sekali (tidak sampai ke agent,
        tidak sampai ke auth). Aman dipakai untuk "cuma balas saya" di grup ramai.
        ``blocked_senders`` dicek lebih dulu dan berlaku di semua chat.
        """
        source = getattr(event, "source", None)
        chat_id = str(getattr(source, "chat_id", "") or "").strip()
        if not chat_id:
            return None

        sender = str(getattr(source, "user_id", "") or "")

        blocked = set(_as_list(_cfg(ctx, "blocked_senders")))
        if _is_owner(sender, blocked):
            logger.warning(
                "chat-tool-guard: blocked sender=%s chat=%s (blocked_senders)", sender, chat_id
            )
            return {"action": "skip", "reason": "chat-tool-guard: sender blocked"}

        reply_only = {c.strip() for c in _as_list(_cfg(ctx, "reply_only_chats"))}
        if not reply_only or chat_id not in reply_only:
            return None

        allowed = set(_as_list(_cfg(ctx, "allowed_senders")))
        if _is_owner(sender, allowed):
            return None

        logger.info("chat-tool-guard: dropped sender=%s chat=%s", sender, chat_id)
        return {"action": "skip", "reason": "chat-tool-guard: sender not allowed"}

    ctx.register_hook("pre_tool_call", _guard)
    ctx.register_hook("pre_gateway_dispatch", _sender_guard)


if __name__ == "__main__":
    raise SystemExit(_selftest())

import time
import server

def t(name, fn, *args):
    s = time.time()
    r = fn(*args)
    print(f"{name}: {time.time() - s:.1f}s ({len(r)} chars)")

t("emails", server.list_unread_emails, 10)
t("chats", server.list_unread_chats, 10)
t("digest (first)", server.unread_digest)
t("digest (second)", server.unread_digest)
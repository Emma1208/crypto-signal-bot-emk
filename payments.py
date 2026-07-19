#!/usr/bin/env python3
"""
Gestion des abonnes - Crypto Signal Bot EMK (Mobile Money RDC)
=============================================================
Stocke les abonnes et les demandes en attente dans un fichier JSON.
Flux : utilisateur paie -> /pay <reference> -> admin /approve -> actif.
"""

import json
import os
import time
from datetime import datetime, timedelta


def _now_iso():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _add_days(days):
    return (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")


class SubscriberStore:
    def __init__(self, path="subscribers.json"):
        self.path = path
        self.data = {"subscribers": {}, "pending": {}}
        self.load()

    def load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    self.data = json.load(f)
                if "subscribers" not in self.data:
                    self.data["subscribers"] = {}
                if "pending" not in self.data:
                    self.data["pending"] = {}
            except Exception:
                pass
        self.save()

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)

    # --- Demandes ---
    def add_pending(self, user_id, mm_reference, name=""):
        self.data["pending"][str(user_id)] = {
            "name": name,
            "mm_reference": mm_reference,
            "requested_at": _now_iso(),
        }
        self.save()

    def list_pending(self):
        return self.data["pending"]

    # --- Approbation / refus (admin) ---
    def approve(self, user_id, days=30, name="", mm_reference=""):
        uid = str(user_id)
        if uid in self.data["pending"]:
            p = self.data["pending"][uid]
            name = name or p.get("name", "")
            mm_reference = mm_reference or p.get("mm_reference", "")
            del self.data["pending"][uid]
        self.data["subscribers"][uid] = {
            "name": name,
            "plan": f"{days}j",
            "paid_until": _add_days(days),
            "mm_reference": mm_reference,
            "status": "active",
            "approved_at": _now_iso(),
        }
        self.save()
        return True

    def deny(self, user_id):
        uid = str(user_id)
        if uid in self.data["pending"]:
            del self.data["pending"][uid]
            self.save()
            return True
        return False

    def revoke(self, user_id):
        uid = str(user_id)
        if uid in self.data["subscribers"]:
            del self.data["subscribers"][uid]
            self.save()
            return True
        return False

    # --- Lecture ---
    def is_active(self, user_id):
        uid = str(user_id)
        s = self.data["subscribers"].get(uid)
        if not s:
            return False
        if s.get("status") != "active":
            return False
        # verif expiration
        try:
            until = datetime.strptime(s["paid_until"], "%Y-%m-%d")
            if until < datetime.now():
                s["status"] = "expired"
                self.save()
                return False
        except Exception:
            pass
        return True

    def get_status(self, user_id):
        uid = str(user_id)
        if uid in self.data["subscribers"]:
            return self.data["subscribers"][uid]
        if uid in self.data["pending"]:
            return {"status": "pending", **self.data["pending"][uid]}
        return {"status": "none"}

    def list_active(self):
        return {k: v for k, v in self.data["subscribers"].items()
                if v.get("status") == "active"}


if __name__ == "__main__":
    # Test unitaire rapide
    import tempfile
    f = tempfile.NamedTemporaryFile(suffix=".json", delete=False).name
    st = SubscriberStore(f)
    st.add_pending(111, "TXN999", "TestUser")
    assert st.list_pending()
    st.approve(111, days=30, name="TestUser")
    assert st.is_active(111)
    assert not st.list_pending()
    print("payments.py : tests OK")

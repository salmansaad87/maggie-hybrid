import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path


SCOPES = {"status", "search", "memory.write"}


class BridgeKeys:
    def __init__(self, database):
        self.database = Path(database)

    def ensure(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS bridge_keys (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    key_hash TEXT NOT NULL UNIQUE,
                    scopes TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    revoked_at TEXT
                );
                CREATE TABLE IF NOT EXISTS bridge_activity (
                    id INTEGER PRIMARY KEY,
                    key_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
        if os.name != "nt":
            os.chmod(self.database, 0o600)

    def create(self, label, scopes):
        self.ensure()
        label = label.strip()
        scopes = sorted(set(scopes))
        if not label or len(label) > 80:
            raise ValueError("Bridge key label must be between 1 and 80 characters.")
        if not scopes or not set(scopes) <= SCOPES:
            raise ValueError("Bridge scopes must be status, search, or memory.write.")
        key = "mgb_" + secrets.token_urlsafe(32)
        key_id = uuid.uuid4().hex[:12]
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """INSERT INTO bridge_keys
                (id, label, key_hash, scopes, created_at)
                VALUES (?, ?, ?, ?, ?)""",
                (
                    key_id,
                    label,
                    digest,
                    json.dumps(scopes),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
        return key_id, key

    def authenticate(self, key):
        if not key:
            return None
        self.ensure()
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        with sqlite3.connect(self.database) as connection:
            rows = connection.execute(
                "SELECT id, key_hash, scopes FROM bridge_keys WHERE revoked_at IS NULL"
            ).fetchall()
        for key_id, key_hash, scopes in rows:
            if hmac.compare_digest(key_hash, digest):
                return {"id": key_id, "scopes": set(json.loads(scopes))}
        return None

    def revoke(self, key_id):
        self.ensure()
        with sqlite3.connect(self.database) as connection:
            cursor = connection.execute(
                "UPDATE bridge_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (datetime.now(timezone.utc).isoformat(), key_id),
            )
        if cursor.rowcount == 0:
            raise ValueError("No active bridge key found with that ID.")

    def list(self):
        self.ensure()
        with sqlite3.connect(self.database) as connection:
            rows = connection.execute(
                "SELECT id, label, scopes, created_at, revoked_at FROM bridge_keys ORDER BY created_at DESC"
            ).fetchall()
        return [
            {
                "id": key_id,
                "label": label,
                "scopes": json.loads(scopes),
                "created_at": created_at,
                "revoked": bool(revoked_at),
            }
            for key_id, label, scopes, created_at, revoked_at in rows
        ]

    def log(self, key_id, operation):
        self.ensure()
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "INSERT INTO bridge_activity(key_id, operation, created_at) VALUES (?, ?, ?)",
                (key_id, operation, datetime.now(timezone.utc).isoformat()),
            )


OPENAPI = {
    "openapi": "3.1.0",
    "info": {
        "title": "Maggie Hybrid Authorized Bridge",
        "version": "1.0.0",
        "description": (
            "Separate, scoped tools for a user-authorized Maggie Hybrid installation. "
            "This API does not proxy or modify any hosted AI model."
        ),
    },
    "servers": [{"url": "https://YOUR-MAGGIE-HTTPS-HOST"}],
    "components": {
        "securitySchemes": {
            "MaggieBridgeKey": {"type": "http", "scheme": "bearer"}
        },
        "schemas": {
            "SearchRequest": {
                "type": "object",
                "required": ["query"],
                "properties": {
                    "query": {"type": "string", "maxLength": 500},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 8},
                },
            },
            "MemoryRequest": {
                "type": "object",
                "required": ["note"],
                "properties": {"note": {"type": "string", "maxLength": 2000}},
            },
        },
    },
    "security": [{"MaggieBridgeKey": []}],
    "paths": {
        "/bridge/v1/status": {
            "get": {
                "operationId": "getMaggieStatus",
                "summary": "Check the authorized Maggie Hybrid bridge",
                "responses": {"200": {"description": "Maggie bridge is reachable"}},
            }
        },
        "/bridge/v1/search": {
            "post": {
                "operationId": "searchMaggieLocalMemory",
                "summary": "Search Maggie's authorized local documents and memory",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/SearchRequest"}
                        }
                    },
                },
                "responses": {"200": {"description": "Matching local excerpts"}},
            }
        },
        "/bridge/v1/memories": {
            "post": {
                "operationId": "saveMaggieMemory",
                "summary": "Save a note to the owner's local Maggie memory",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/MemoryRequest"}
                        }
                    },
                },
                "responses": {"200": {"description": "Memory saved locally"}},
            }
        },
    },
}

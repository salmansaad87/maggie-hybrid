import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


class MemoryStore:
    def __init__(self, database, knowledge_dir, data_dir):
        self.database = Path(database)
        self.knowledge_dir = Path(knowledge_dir)
        self.data_dir = Path(data_dir)

    def ensure(self, legacy_rows):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.knowledge_dir.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY,
                    session TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS messages_session_id ON messages(session, id);
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            migrated = connection.execute(
                "SELECT value FROM settings WHERE key = 'legacy_chat_migrated'"
            ).fetchone()
            if not migrated:
                for row in legacy_rows:
                    if not isinstance(row, dict) or row.get("role") not in ("user", "assistant"):
                        continue
                    connection.execute(
                        "INSERT INTO messages(session, role, content, created_at) VALUES (?, ?, ?, ?)",
                        (
                            str(row.get("session", "")),
                            row["role"],
                            str(row.get("content", "")),
                            str(row.get("time", datetime.now(timezone.utc).isoformat())),
                        ),
                    )
                connection.execute(
                    "INSERT INTO settings(key, value) VALUES ('legacy_chat_migrated', '1')"
                )
            connection.commit()
        if os.name != "nt":
            os.chmod(self.database, 0o600)

    def history(self, session, limit=8):
        with sqlite3.connect(self.database) as connection:
            return connection.execute(
                "SELECT role, content FROM messages WHERE session = ? ORDER BY id DESC LIMIT ?",
                (session, limit),
            ).fetchall()[::-1]

    def recent_messages(self, limit=1000):
        with sqlite3.connect(self.database) as connection:
            return connection.execute(
                "SELECT content FROM messages ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()

    def recent_memories(self, limit=1000):
        with sqlite3.connect(self.database) as connection:
            return connection.execute(
                "SELECT content FROM memories ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()

    def save_message(self, session, role, content):
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "INSERT INTO messages(session, role, content, created_at) VALUES (?, ?, ?, ?)",
                (session, role, content, datetime.now(timezone.utc).isoformat()),
            )

    def remember(self, note):
        created_at = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.database) as connection:
            cursor = connection.execute(
                "INSERT INTO memories(content, created_at) VALUES (?, ?)",
                (note, created_at),
            )
            memory_id = cursor.lastrowid
        with (self.knowledge_dir / "My-Memory.md").open("a", encoding="utf-8") as file:
            file.write(f"\n\n## {created_at}\n{note}\n")
        return memory_id

    def export_memories(self, ids):
        if not ids:
            raise ValueError("Select at least one memory ID.")
        placeholders = ",".join("?" for _ in ids)
        with sqlite3.connect(self.database) as connection:
            rows = connection.execute(
                f"SELECT id, content, created_at FROM memories WHERE id IN ({placeholders}) ORDER BY id",
                tuple(ids),
            ).fetchall()
        found = {row[0] for row in rows}
        missing = sorted(set(ids) - found)
        if missing:
            raise ValueError("Unknown memory IDs: " + ", ".join(map(str, missing)))
        return {
            "version": 1,
            "memories": [
                {"content": content, "created_at": created_at}
                for _, content, created_at in rows
            ],
        }

    def import_memories(self, payload):
        if not isinstance(payload, dict) or payload.get("version") != 1:
            raise ValueError("Unsupported memory backup format.")
        memories = payload.get("memories")
        if not isinstance(memories, list) or len(memories) > 1000:
            raise ValueError("Backup must contain at most 1000 memories.")
        imported = 0
        with sqlite3.connect(self.database) as connection:
            for item in memories:
                if not isinstance(item, dict):
                    raise ValueError("Invalid memory record.")
                content, created_at = item.get("content"), item.get("created_at")
                if (
                    not isinstance(content, str)
                    or len(content) > 100_000
                    or not isinstance(created_at, str)
                    or len(created_at) > 64
                ):
                    raise ValueError("Invalid memory content or timestamp.")
                exists = connection.execute(
                    "SELECT 1 FROM memories WHERE content = ? AND created_at = ?",
                    (content, created_at),
                ).fetchone()
                if not exists:
                    connection.execute(
                        "INSERT INTO memories(content, created_at) VALUES (?, ?)",
                        (content, created_at),
                    )
                    imported += 1
        return imported

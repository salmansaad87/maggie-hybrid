import json
import os
import sqlite3
from pathlib import Path


BUILTINS = {
    "local_research": {
        "name": "Local research",
        "description": "Search imported documents and local memory.",
        "entrypoint": "local_search",
        "capabilities": ("memory.read",),
    },
    "creative_studio": {
        "name": "Creative studio",
        "description": "Write generated projects to Maggie's outputs folder.",
        "entrypoint": "output_writer",
        "capabilities": ("outputs.write",),
    },
    "cloud_model": {
        "name": "Hosted model",
        "description": "Send chat prompts to the configured hosted AI provider.",
        "entrypoint": "model_engine",
        "capabilities": ("network.ai",),
    },
    "live_research": {
        "name": "Live research",
        "description": "Send explicit web-search queries to the configured search provider.",
        "entrypoint": "web_search",
        "capabilities": ("network.search",),
    },
    "system_diagnostics": {
        "name": "System diagnostics",
        "description": "Read basic OS, resource, and local-service status.",
        "entrypoint": "diagnostics",
        "capabilities": ("system.read",),
    },
    "vpn_status": {
        "name": "VPN diagnostics",
        "description": "Read VPN tool and interface status; does not create tunnels.",
        "entrypoint": "vpn_status",
        "capabilities": ("network.status",),
    },
    "book_studio": {
        "name": "Book studio",
        "description": "Draft, edit, proofread, validate, and export Markdown books.",
        "entrypoint": "book_studio",
        "capabilities": ("outputs.write",),
    },
}


class PluginManager:
    def __init__(self, database):
        self.database = Path(database)

    def ensure(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS plugins (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    entrypoint TEXT NOT NULL,
                    capabilities TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS plugin_permissions (
                    plugin_id TEXT NOT NULL,
                    capability TEXT NOT NULL,
                    approved INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(plugin_id, capability),
                    FOREIGN KEY(plugin_id) REFERENCES plugins(id)
                );
                """
            )
            for plugin_id, definition in BUILTINS.items():
                connection.execute(
                    """INSERT OR IGNORE INTO plugins
                    (id, name, description, entrypoint, capabilities, enabled)
                    VALUES (?, ?, ?, ?, ?, 1)""",
                    (
                        plugin_id,
                        definition["name"],
                        definition["description"],
                        definition["entrypoint"],
                        json.dumps(definition["capabilities"]),
                    ),
                )
                for capability in definition["capabilities"]:
                    connection.execute(
                        """INSERT OR IGNORE INTO plugin_permissions
                        (plugin_id, capability, approved) VALUES (?, ?, 0)""",
                        (plugin_id, capability),
                    )
        if os.name != "nt":
            os.chmod(self.database, 0o600)

    def list_plugins(self):
        self.ensure()
        with sqlite3.connect(self.database) as connection:
            rows = connection.execute(
                "SELECT id, name, description, entrypoint, capabilities, enabled FROM plugins ORDER BY name"
            ).fetchall()
            approvals = connection.execute(
                "SELECT plugin_id, capability, approved FROM plugin_permissions"
            ).fetchall()
        approved = {(plugin_id, capability): bool(value) for plugin_id, capability, value in approvals}
        return [
            {
                "id": plugin_id,
                "name": name,
                "description": description,
                "entrypoint": entrypoint,
                "enabled": bool(enabled),
                "capabilities": [
                    {"name": capability, "approved": approved.get((plugin_id, capability), False)}
                    for capability in json.loads(capabilities)
                ],
            }
            for plugin_id, name, description, entrypoint, capabilities, enabled in rows
        ]

    def set_enabled(self, plugin_id, enabled):
        self.ensure()
        if plugin_id not in BUILTINS or not isinstance(enabled, bool):
            raise ValueError("Unknown plugin or invalid enabled state.")
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE plugins SET enabled = ? WHERE id = ?",
                (int(enabled), plugin_id),
            )

    def set_permission(self, plugin_id, capability, approved):
        self.ensure()
        definition = BUILTINS.get(plugin_id)
        if (
            not definition
            or capability not in definition["capabilities"]
            or not isinstance(approved, bool)
        ):
            raise ValueError("Unknown plugin capability or invalid approval state.")
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE plugin_permissions SET approved = ? WHERE plugin_id = ? AND capability = ?",
                (int(approved), plugin_id, capability),
            )

    def allowed(self, plugin_id, capability):
        self.ensure()
        with sqlite3.connect(self.database) as connection:
            result = connection.execute(
                """SELECT p.enabled, pp.approved
                FROM plugins p JOIN plugin_permissions pp ON pp.plugin_id = p.id
                WHERE p.id = ? AND pp.capability = ?""",
                (plugin_id, capability),
            ).fetchone()
        return bool(result and result[0] and result[1])

    def require(self, plugin_id, capability):
        if not self.allowed(plugin_id, capability):
            raise PermissionError(
                f"Permission required: enable {plugin_id} and approve {capability} in plugin settings."
            )

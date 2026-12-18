import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def export_encrypted(store, memory_ids, destination):
    age = shutil.which("age")
    if not age:
        raise RuntimeError("Install age to create encrypted sync files.")
    payload = store.export_memories(memory_ids)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=store.data_dir, prefix=".maggie-sync-", delete=False
        ) as file:
            temporary_path = Path(file.name)
            os.chmod(temporary_path, 0o600)
            json.dump(payload, file, ensure_ascii=False)
        subprocess.run(
            [age, "--passphrase", "--output", str(destination), str(temporary_path)],
            check=True,
            timeout=120,
        )
    finally:
        if temporary_path:
            temporary_path.unlink(missing_ok=True)
    return destination


def import_encrypted(store, source):
    age = shutil.which("age")
    if not age:
        raise RuntimeError("Install age to import encrypted sync files.")
    source = Path(source)
    if not source.is_file() or source.stat().st_size > 5_000_000:
        raise ValueError("Encrypted sync file is missing or exceeds 5 MB.")
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=store.data_dir, prefix=".maggie-restore-", delete=False
        ) as file:
            temporary_path = Path(file.name)
        os.chmod(temporary_path, 0o600)
        subprocess.run(
            [age, "--decrypt", "--output", str(temporary_path), str(source)],
            check=True,
            timeout=120,
        )
        if temporary_path.stat().st_size > 2_000_000:
            raise ValueError("Decrypted memory backup exceeds 2 MB.")
        payload = json.loads(temporary_path.read_text(encoding="utf-8"))
        return store.import_memories(payload)
    finally:
        if temporary_path:
            temporary_path.unlink(missing_ok=True)

import os
import platform
import shutil
import socket


def system_report(root, local_api_check):
    disk = shutil.disk_usage(root)
    report = [
        f"Operating system: {platform.platform()}",
        f"Python: {platform.python_version()}",
        f"CPU cores reported: {os.cpu_count() or 'unknown'}",
        f"Disk free at app location: {disk.free // (1024 ** 3)} GiB",
        "Local services:",
    ]
    for service, host, port in (
        ("Ollama", "127.0.0.1", 11434),
        ("ComfyUI", "127.0.0.1", 8188),
    ):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                state = "reachable"
        except OSError:
            state = "not detected"
        report.append(f"  {service}: {state}")
    try:
        local_api_check("/api/tags")
        report.append("  Ollama API: responding")
    except Exception as error:
        report.append(f"  Ollama API: unavailable ({error})")
    report.append("VPN tools (status only):")
    report.extend(
        f"  {name}: {'installed' if shutil.which(name) else 'not detected'}"
        for name in ("wg", "openvpn", "wireguard")
    )
    report.append("No tunnels, scans, or system configuration changes were performed.")
    return "\n".join(report)


def vpn_report():
    tools = ("wg", "openvpn", "wireguard")
    return "\n".join(
        f"{name}: {'installed' if shutil.which(name) else 'not detected'}"
        for name in tools
    ) + "\nRead-only status only; Maggie does not create tunnels or forward ports."

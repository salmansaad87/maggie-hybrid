# Maggie Hybrid

`maggie_offline.py` is an independent, local-first assistant and creative workbench; it does not change or interact with the Uniswap contracts. Its replaceable core services live in `maggie_core/` (memory, model engine, plugin manager, diagnostics, and encrypted memory sync). Run it with Python 3:

```sh
python3 maggie_offline.py
```

By default, chat uses the local Ollama API at `127.0.0.1:11434` and the `qwen2.5:1.5b` model. Install Ollama, start its local service, and run `ollama pull qwen2.5:1.5b` for offline chat. Set `MAGGIE_LOCAL_MODEL` to select another installed local model. For OpenAI, set `OPENAI_API_KEY` and `OPENAI_MODEL`; for another OpenAI-compatible provider, set `MAGGIE_API_URL`, `MAGGIE_API_KEY`, and `MAGGIE_MODEL`. Configure several providers together to switch between them. The ECLIPSE black, gold, and platinum web UI and SQLite database can be started with:

```sh
python3 maggie_offline.py --server
```

Open `http://127.0.0.1:8765`. Maggie starts in local mode; the UI switches between any configured local or hosted providers. If a hosted provider becomes unreachable, the engine attempts local inference and indicates the fallback. Explicit offline recovery mode keeps memory search, conversation history, and local file listings available without AI. Conversations, memories, plugin approvals, and hashed API keys are stored in `local-data/maggie.sqlite3`; imported files and the editable memory mirror remain under `knowledge/`.

To allow other devices on a trusted private network to use the web app, use HTTPS and a password. Provide a TLS certificate whose subject alternative name matches the address clients will use, its private key, and a password of at least 16 characters:

```sh
MAGGIE_SERVER_PASSWORD='use-a-long-unique-password' \
python3 maggie_offline.py --server --lan --cert maggie-lan.crt --key maggie-lan.key
```

Then connect from another device using `https://<this-computer-private-ip>:8765`. The browser will request HTTP Basic credentials; use username `maggie` and the configured password. The server accepts private-network clients only; it does not discover, control, or run commands on other devices. Configure your operating system firewall to allow the chosen port only on your private network. Do not expose this service to the public internet.

Hosted AI is optional and permission-gated. For OpenAI, create an API key through the OpenAI API platform (a ChatGPT subscription alone does not include API access; API billing is separate), then start Maggie with:

```sh
OPENAI_API_KEY=your-openai-api-key \
OPENAI_MODEL=gpt-4o-mini \
python3 maggie_offline.py --server
```

The app remains Maggie's own UI and database. Grant the `cloud_model:network.ai` capability in **Modules & permissions**, then select OpenAI; choose `local` to return to Ollama. Provider keys stay in the server environment and are not the same as Maggie client API keys. For a second OpenAI-compatible provider, configure `MAGGIE_API_URL`, `MAGGIE_API_KEY`, and `MAGGIE_MODEL` alongside the OpenAI variables; both providers can then be selected in the same UI.

```sh
MAGGIE_API_URL=https://your-provider.example/v1/chat/completions \
MAGGIE_API_KEY=your-key \
MAGGIE_MODEL=your-model \
python3 maggie_offline.py
```

Provider keys are sent only to their configured endpoints. Use `/online local`, `/online openai`, or `/online custom` to change provider in the terminal. Network capabilities are denied until explicitly approved in the plugin panel or with `--grant-plugin live_research:network.search`. Web search is always an explicit action: configure a [Brave Search API](https://brave.com/search/api/) key as `BRAVE_SEARCH_API_KEY`, then use `/web your question` or select live search in the UI. Search queries go to Brave, and results may be sent to the selected AI provider.

Plugin permissions and API keys have no automatic expiry; they remain active until manually revoked. Maggie imposes no account/session expiry or application-level usage quota, but keeps per-request and output-size safety bounds, and hosted providers may enforce their own billing and rate limits. The plugin manager only enables reviewed built-in modules; it does not execute downloaded or third-party code.

Maggie also provides its own OpenAI-compatible API at `POST /v1/chat/completions`. Create a separate client key (printed once; only its hash is stored in SQLite), then use it as a Bearer token:

```sh
python3 maggie_offline.py --create-api-key local-client
curl http://127.0.0.1:8765/v1/chat/completions \
  -H "Authorization: Bearer <Maggie-key>" \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Hello"}]}'
```

Use `--list-api-keys` to list key IDs and status, and `--revoke-api-key <ID>` to revoke one. Maggie API keys authenticate clients to Maggie; they do not grant OpenAI access. The API uses the currently selected backend and does not persist API request conversations; web UI conversations and memories are stored locally in SQLite. API keys do not expire automatically.

**ChatGPT tool bridge:** Maggie also exposes a separate, restricted Action API at `/bridge/v1/`. It does not replace, fine-tune, or modify OpenAI's hosted model. The OpenAPI 3.1 schema is at `/bridge/openapi.json`; its only tools are status, local search, and (if separately granted) saving a memory note. Create a key with only the required scopes:

```sh
python3 maggie_offline.py --create-bridge-key chatgpt-research --bridge-scopes status,search
# Add memory.write only if you explicitly want ChatGPT to save notes:
python3 maggie_offline.py --create-bridge-key chatgpt-memory --bridge-scopes status,search,memory.write
python3 maggie_offline.py --list-bridge-keys
python3 maggie_offline.py --revoke-bridge-key <ID>
```

In a ChatGPT custom GPT Action, import the schema and set its server URL to your Maggie HTTPS address; enter the `mgb_...` key as a Bearer credential. Keep the key private. Keys are stored as hashes, do not expire automatically, and stay active until revoked. Calls are logged without storing request contents. **The local-only server is not reachable by ChatGPT on the internet.** The LAN mode is restricted to private clients and is likewise not an internet bridge. To connect ChatGPT's hosted service to your PC, you must independently arrange an authorized, HTTPS-protected, public ingress/relay and firewall policy; Maggie does not create tunnels, open ports, or expose itself automatically. Do not publish the bridge or use an untrusted relay.

Selective memory sync uses the `age` command-line tool. `/memories` lists IDs; export and import prompt for an encryption passphrase and merge records without replacing existing memories:

```sh
python3 maggie_offline.py --sync-export selected-memories.age --memory-ids 1,3
python3 maggie_offline.py --sync-import selected-memories.age
```

Only explicitly selected memories are included. Maggie does not upload the encrypted file; move it yourself between authorized devices or through a storage service you trust. Local memory remains on the device unless you export it.

The plugin manager is deny-by-default for external capabilities; provider access, web search, diagnostics, and output-writing permissions are explicitly granted and remain until revoked. Only reviewed built-in modules run—reading a code file or plugin manifest never executes it, and Maggie does not self-modify or auto-install updates.

The independent Book Studio module supports Markdown drafts, AI-assisted edits and proofreading, ISBN-13 checksum checks, EPUB 3 export through Pandoc, PDF export, and an ONIX 3.0 metadata draft. `/book new Title | Author | eng | ISBN-13` creates a manuscript; `/book edit file.md | instruction`, `/book proofread file.md`, `/book validate file.md`, and `/book publish file.md | epub|pdf|onix|html` operate within `outputs/books/`. EPUBCheck runs automatically when installed. This provides standards-oriented checks, not publisher, ISBN-agency, ONIX-recipient, EPUB, or PDF/X certification; final review and validation by the intended distributor/printer are required.

Other commands provide local reference search, document imports, responsive website design, 3D animation, video generation (FFmpeg required), educational token/blockchain/AMM examples, read-only OS diagnostics, and VPN-tool status. `/diagnose` and `/vpn` require permission. Maggie does not create arbitrary tunnels, forward ports, remotely control devices, or execute model-generated code. Generated websites use standard HTML/CSS for current desktop and mobile browsers. Update checks may be added later, but software updates must remain user-reviewed and manually applied.


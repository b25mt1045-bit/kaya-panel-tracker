# Installing Panel Tracker on Windows (Claude Desktop)

About 10 minutes. Pick **one** way: **A** (recommended, no terminal after step 1) or **B** (from source). Installing both makes every tool show up twice.

> **Had it installed before and it showed "failed" or "disconnected"?** Older builds crashed on Windows at startup (`UnicodeDecodeError: 'charmap' codec can't decode byte 0x90`). Windows reads text files in a different encoding than Mac. This is fixed. Uninstall the old one first (Claude Desktop → **Settings → Extensions → Panel Tracker → Uninstall**), then follow A with the new `panel-tracker.mcpb`.

## What you need
- **Claude Desktop for Windows**, latest version, signed in ([claude.ai/download](https://claude.ai/download)). If it's old, update it: **Help → Check for updates**.
- **A free Gemini API key**: [aistudio.google.com/apikey](https://aistudio.google.com/apikey) → *Create API key* → copy it. No card needed. The demo projects open even before the key works.
- **uv** (installs Python for Panel Tracker). Open **PowerShell** (Start menu → type `PowerShell`) and paste:
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
  Close PowerShell, open a new one, and check it worked:
  ```powershell
  uv --version
  ```
  It should print a version number. If it says *not recognized*, sign out of Windows and back in, then try again.

## A. One-click extension (recommended)
1. **Fully quit Claude Desktop**: right-click the Claude icon in the system tray (bottom-right, near the clock; maybe under the **^** arrow) → **Quit**. Closing the window isn't enough. Then open it again. This lets it see the newly installed uv.
2. **Install the extension from inside Claude Desktop.** Save `panel-tracker.mcpb` to Downloads first (don't open it straight from WhatsApp or the browser). Then in Claude Desktop go to **Settings → Extensions → Advanced settings → Install Extension…** and choose the file. You can also drag the file onto the Extensions page. Double-clicking only works if Windows links `.mcpb` files to Claude. If Windows asks *"Select an app to open this .mcpb file"*, close that box without choosing an app (never pick Notepad, VS Code or "Always") and use the Settings route.
3. Click **Install**. When asked:
   - **Gemini API key:** paste your key.
   - **Your projects folder:** keep the default (`Documents\Panel Tracker`) or pick any folder.
4. In **Settings → Extensions**, check that **Panel Tracker** is switched **on**.
5. **Wait about 1–2 minutes the first time.** Claude Desktop downloads Python and Panel Tracker's packages in the background. If it says *failed* in that first minute, fully quit and reopen Claude Desktop (step 1) once.
6. Start a **new chat** and type: **`Show me Panel Tracker`**. You should see the project list. Click **alpha**. The extension comes with 15 sample projects (the demo *alpha*, 12 test projects and 2 hand-written real-style ones) and the answers already worked out for them, so they open instantly without using your key; your own projects are kept separately in the projects folder.

To check your own documents: in the project list click **＋ New project**, give it a name, and drop the PDFs, spreadsheets and photos into the folder that opens in File Explorer. Then press **Check again**. With a valid key, a new project takes about a minute the first time.

## B. From source (if A doesn't work)
1. Install Git: in PowerShell, `winget install --id Git.Git -e`, then open a new PowerShell.
2. Download and set up:
   ```powershell
   cd $HOME
   ```
   ```powershell
   git clone https://github.com/b25mt1045-bit/kaya-panel-tracker.git
   ```
   ```powershell
   cd kaya-panel-tracker; uv sync
   ```
3. Note two paths for the next step:
   ```powershell
   where.exe uv; (Get-Location).Path
   ```
   For example `C:\Users\Asha\.local\bin\uv.exe` and `C:\Users\Asha\kaya-panel-tracker`.
4. In Claude Desktop: **Settings → Developer → Edit Config**. This opens `claude_desktop_config.json` (normally `%APPDATA%\Claude\claude_desktop_config.json`). Replace everything in it with the block below. Use **your** two paths with **double backslashes** (`\\`), and paste your key:
   ```json
   {
     "mcpServers": {
       "panel-tracker": {
         "command": "C:\\Users\\YOU\\.local\\bin\\uv.exe",
         "args": ["--directory", "C:\\Users\\YOU\\kaya-panel-tracker", "run", "panel-tracker"],
         "env": {
           "GEMINI_API_KEY": "paste-your-key-here",
           "PYTHONUTF8": "1"
         }
       }
     }
   }
   ```
   If the file already had other servers in `mcpServers`, keep them and just add the `"panel-tracker": {…}` entry. Save the file.
5. Fully quit Claude Desktop (tray icon → Quit) and reopen it. **Settings → Developer** should show **panel-tracker: running**.
6. New chat: **`Show me Panel Tracker`**. Way B starts without saved answers, so the first time each demo project opens, the agents read its documents live (about 1–2 minutes with a valid key). After that it's instant.

## If it still doesn't work

| What you see | What to do |
|---|---|
| Panel Tracker shows **failed / disconnected** | Read the log (see below). If it mentions `UnicodeDecodeError` or `charmap`, you have an old build: uninstall it and install the new `.mcpb` (A). For B, add `"PYTHONUTF8": "1"` to `env`. |
| Log says **`spawn uv ENOENT`** or *uv not found* | uv isn't installed or Claude Desktop started before it was. Do *What you need → uv* again, then fully quit and reopen Claude Desktop. For B, use the full `uv.exe` path from `where.exe uv`. |
| Fails only in the first 1–2 minutes | First start is still installing packages. Wait, then fully quit and reopen Claude Desktop. |
| Log mentions **proxy, SSL, certificate** or a download failing | A company network or antivirus is blocking the Python download. Try a home network or phone hotspot for the first start. |
| *Show me Panel Tracker* gets a normal reply with no project list | Panel Tracker is off. Turn it on in **Settings → Extensions** (A) or check **Settings → Developer** (B), then start a **new** chat. |
| Answers come as text tables, not the interactive dashboard | Update Claude Desktop (**Help → Check for updates**). The text answers are the same content. |
| Every tool appears twice | Both A and B are installed. Remove one (uninstall the extension, or delete the `panel-tracker` entry from the config). |
| "Gemini key is not valid" on your own documents | Make a new key at aistudio.google.com/apikey. To update it in A: **Settings → Extensions → Panel Tracker → Configure**. The demo projects work without it. |
| The new-project folder doesn't open | Open it yourself: `Documents\Panel Tracker\<project name>`, drop the files in, then press **Check again**. |
| JSON error after editing the config (B) | A missing comma or single `\` in a path. Paste the block again and use `\\` in paths. |

**Where the log is:** **Settings → Developer → panel-tracker → Open Logs Folder**, or paste `%APPDATA%\Claude\logs` into File Explorer's address bar. Open the file whose name contains `panel-tracker` or `Panel Tracker`. If you're still stuck, send the last 30 lines of that file and a screenshot of **Settings → Extensions** (or **Developer**). Don't send your key: delete it from anything you share.

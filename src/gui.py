import asyncio
import json
import logging
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, scrolledtext, messagebox

from src.mcp_server import (
    MCPServer,
    CreateRepoInput,
    RepoIdentifier,
    ListReposInput,
    UpdateRepoInput,
    DeleteRepoInput,
    GenerateReadmeInput,
)
from src import llm
from src.github_auth import (
    get_stored_token,
    set_env_value,
    clear_token,
    get_username,
    open_in_chrome,
    request_device_code,
    poll_for_token,
)

# Every run is logged to logs/gui.log so failures can be diagnosed afterwards.
LOG_PATH = Path(__file__).parents[1] / "logs" / "gui.log"
log = logging.getLogger("github_automation.gui")


def _setup_logging() -> None:
    LOG_PATH.parent.mkdir(exist_ok=True)
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)

# ---------------------------------------------------------------------------
# Main application class
# ---------------------------------------------------------------------------
class GitHubAutomationApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("GitHub Automation – Tkinter UI")
        # Full‑screen window (covers the whole monitor)
        self.state('zoomed')
        self.configure(background="#f0f0f0")

        self.command_var = tk.StringVar(value="create_repo")
        self.input_widgets = {}
        self.token = get_stored_token()
        # Background threads report back through this queue; only the
        # Tk main loop touches widgets.
        self._events = queue.Queue()

        self._build_ui()
        self.after(100, self._process_events)
        if self.token:
            self.status_var.set("Checking saved login…")
            self._run_in_thread(self._check_saved_token, self.token)
        else:
            self.status_var.set("Not logged in")

    # -------------------------------------------------------------------
    # UI construction
    # -------------------------------------------------------------------
    def _build_ui(self):
        # Header
        header = ttk.Label(self, text="GitHub Automation", font=("Helvetica", 18, "bold"))
        header.pack(pady=10)

        # Login / account bar
        account_frame = ttk.LabelFrame(self, text="GitHub Account")
        account_frame.pack(pady=5, fill="x", padx=20)
        top_row = ttk.Frame(account_frame)
        top_row.pack(fill="x", padx=5, pady=5)
        self.status_var = tk.StringVar()
        ttk.Label(top_row, textvariable=self.status_var, font=("Helvetica", 12)).pack(side="left")
        self.logout_btn = ttk.Button(top_row, text="LOGOUT", command=self._logout)
        self.logout_btn.pack(side="right", padx=5)
        self.login_btn = ttk.Button(top_row, text="LOGIN", command=self._start_login)
        self.login_btn.pack(side="right", padx=5)

        # Shown only while a login is in progress
        self.code_frame = ttk.Frame(account_frame)
        self.code_var = tk.StringVar()
        ttk.Label(self.code_frame, text="Enter this code in the browser:", font=("Helvetica", 11)).pack(side="left", padx=5)
        ttk.Label(self.code_frame, textvariable=self.code_var, font=("Consolas", 22, "bold"), foreground="#0a58ca").pack(side="left", padx=10)
        ttk.Button(self.code_frame, text="Copy code", command=self._copy_code).pack(side="left", padx=5)
        self.reopen_btn = ttk.Button(self.code_frame, text="Open browser again")
        self.reopen_btn.pack(side="left", padx=5)

        # Command selector
        cmd_frame = ttk.Frame(self)
        cmd_frame.pack(pady=5, fill="x", padx=20)
        ttk.Label(cmd_frame, text="Command:", font=("Helvetica", 12)).pack(side="left")
        cmd_options = [
            "create_repo",
            "get_repo",
            "list_repos",
            "update_repo",
            "delete_repo",
            "generate_readmes",
        ]
        cmd_menu = ttk.OptionMenu(
            cmd_frame,
            self.command_var,
            self.command_var.get(),
            *cmd_options,
            command=self._command_changed,
        )
        cmd_menu.pack(side="left", padx=10)

        # Dynamic inputs area
        self.inputs_container = ttk.LabelFrame(self, text="Parameters")
        self.inputs_container.pack(pady=10, fill="both", expand=True, padx=20)

        # Run button
        self.run_btn = ttk.Button(self, text="Run", command=self._run_command)
        self.run_btn.pack(pady=5)

        # Output area (scrollable)
        output_frame = ttk.LabelFrame(self, text="Output")
        output_frame.pack(pady=10, fill="both", expand=True, padx=20)
        self.output_text = scrolledtext.ScrolledText(
            output_frame, wrap="word", height=15, font=("Consolas", 10)
        )
        self.output_text.pack(fill="both", expand=True)

        # Initialise fields for the default command
        self._command_changed(self.command_var.get())

    # -------------------------------------------------------------------
    # Login / logout
    # -------------------------------------------------------------------
    def _run_in_thread(self, func, *args):
        def worker():
            try:
                func(*args)
            except Exception as exc:
                self._events.put(("error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _process_events(self):
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == "code":
                device_data = event[1]
                self.code_var.set(device_data["user_code"])
                self.reopen_btn.configure(command=lambda: open_in_chrome(device_data["verification_uri"]))
                self.code_frame.pack(fill="x", padx=5, pady=(0, 8))
                self._copy_code()
                self.status_var.set("Code copied – paste it in the browser and click Authorize…")
            elif kind == "logged_in":
                self.token, username = event[1], event[2]
                self.code_frame.pack_forget()
                self.status_var.set(f"✅ Logged in as {username}" if username else "✅ Logged in")
                self.login_btn.state(["!disabled"])
            elif kind == "token_invalid":
                self.token = None
                self.status_var.set("Saved login expired – click LOGIN")
            elif kind == "progress":
                self._show_output(event[1])
            elif kind == "enhanced":
                prompt_box = self.input_widgets.get("prompt")
                if isinstance(prompt_box, tk.Text) and prompt_box.winfo_exists():
                    prompt_box.delete("1.0", tk.END)
                    prompt_box.insert("1.0", event[1])
                self._show_output("✨ Prompt enhanced (see the prompt box).\n⏳ Reading the repo and writing README files with AI… this can take a minute.")
            elif kind == "readme_done":
                self.run_btn.state(["!disabled"])
                result = event[1]
                text = json.dumps(result.dict(), indent=2)
                if result.skipped_files:
                    text += "\n\nℹ️ Skipped because a README already exists – tick 'Overwrite existing' to replace them."
                self._show_output(text)
                # Always tell the user plainly what happened
                if result.pr_url:
                    messagebox.showinfo("Done", f"Created {len(result.created_files)} README file(s) in a Pull Request:\n\n{result.pr_url}\n\nThey appear on your main branch only after you merge the PR.")
                elif result.created_files:
                    messagebox.showinfo("Done", "Committed README file(s) to the branch:\n\n" + "\n".join(result.created_files))
                else:
                    messagebox.showwarning("Nothing written", "No README was created.\n\n" + (
                        "All of these already exist: " + ", ".join(result.skipped_files) + "\nTick 'Overwrite existing' to replace them."
                        if result.skipped_files else
                        "No folder with code files was found. Write a README prompt to get a root README."
                    ))
            elif kind == "readme_error":
                self.run_btn.state(["!disabled"])
                self._show_output(f"❌ {event[1]}")
                messagebox.showerror("Error", event[1])
            elif kind == "error":
                self.code_frame.pack_forget()
                self.login_btn.state(["!disabled"])
                self.status_var.set("Login failed" if not self.token else self.status_var.get())
                messagebox.showerror("Error", event[1])
        self.after(100, self._process_events)

    def _check_saved_token(self, token):
        username = get_username(token)
        if username:
            self._events.put(("logged_in", token, username))
        else:
            self._events.put(("token_invalid",))

    def _login_flow(self):
        device_data = request_device_code()
        self._events.put(("code", device_data))
        open_in_chrome(device_data["verification_uri"])
        token = poll_for_token(device_data)
        self._events.put(("logged_in", token, get_username(token)))

    def _start_login(self):
        self.login_btn.state(["disabled"])
        self.status_var.set("Getting login code from GitHub…")
        self._run_in_thread(self._login_flow)

    def _copy_code(self):
        self.clipboard_clear()
        self.clipboard_append(self.code_var.get())

    def _logout(self):
        clear_token()
        self.token = None
        self.code_frame.pack_forget()
        self.status_var.set("Logged out – click LOGIN to sign in with another account")

    def _show_output(self, text: str):
        self.output_text.delete("1.0", tk.END)
        self.output_text.insert(tk.END, text)

    # -------------------------------------------------------------------
    # README generation (runs in a thread – LLM calls take a while)
    # -------------------------------------------------------------------
    def _ensure_groq_key(self) -> bool:
        """Save the key typed in the form; warn (never fail silently) if there is none."""
        field = self.input_widgets.get("groq_key")
        typed = field.get().strip() if field else ""
        if typed and typed != (llm._setting("GROQ_API_KEY") or ""):
            set_env_value("GROQ_API_KEY", typed)
            log.info("Saved new GROQ_API_KEY to .env")
        if llm._setting("GROQ_API_KEY"):
            return True
        log.info("README run blocked: no GROQ_API_KEY")
        self._show_output("❌ Groq API key missing – nothing was sent to GitHub.")
        messagebox.showwarning(
            "Groq API key needed",
            "AI README writing needs a free Groq API key.\n\n"
            "1. Open https://console.groq.com/keys and create a key\n"
            "2. Paste it in the 'Groq API key' field and click Run again",
        )
        return False

    def _start_readme_job(self, payload, enhance: bool):
        self.run_btn.state(["disabled"])
        if enhance:
            self._show_output("⏳ Reading the repo and enhancing your prompt…")
        elif payload.user_prompt:
            self._show_output("⏳ Reading the repo and writing README files with AI… this can take a minute.")
        else:
            self._show_output("⏳ Generating template README files…")

        async def job():
            mcp = MCPServer(token=self.token)
            try:
                if enhance:
                    payload.user_prompt = await mcp.enhance_readme_prompt(payload)
                    self._events.put(("enhanced", payload.user_prompt))
                return await mcp.generate_and_push_readmes(payload)
            finally:
                await mcp.close()

        def worker():
            log.info("README run started: %s/%s branch=%s prompt=%s enhance=%s pr=%s overwrite=%s folders=%s",
                     payload.owner, payload.repo, payload.branch, bool(payload.user_prompt), enhance,
                     payload.create_pr, payload.overwrite_existing, payload.folder_readmes)
            try:
                result = asyncio.run(job())
                log.info("README run finished: %s", result)
                self._events.put(("readme_done", result))
            except Exception as exc:
                log.exception("README run failed")
                self._events.put(("readme_error", str(exc) or type(exc).__name__))

        threading.Thread(target=worker, daemon=True).start()

    # -------------------------------------------------------------------
    # When the selected command changes, rebuild the input widgets.
    # -------------------------------------------------------------------
    def _clear_inputs(self):
        for widget in self.inputs_container.winfo_children():
            widget.destroy()
        self.input_widgets.clear()

    def _command_changed(self, cmd: str):
        self._clear_inputs()
        # Helper to create a labelled entry
        def add_entry(label, var_name, default="", show=""):
            frame = ttk.Frame(self.inputs_container)
            frame.pack(fill="x", pady=2, padx=5)
            ttk.Label(frame, text=label, width=20).pack(side="left")
            entry = ttk.Entry(frame, show=show)
            entry.pack(side="left", fill="x", expand=True)
            entry.insert(0, default)
            self.input_widgets[var_name] = entry

        def add_text(label, var_name, height=6):
            frame = ttk.Frame(self.inputs_container)
            frame.pack(fill="both", expand=True, pady=2, padx=5)
            ttk.Label(frame, text=label, width=20).pack(side="left", anchor="n")
            box = scrolledtext.ScrolledText(frame, wrap="word", height=height, font=("Consolas", 10))
            box.pack(side="left", fill="both", expand=True)
            self.input_widgets[var_name] = box

        def add_checkbox(label, var_name, default=False):
            var = tk.BooleanVar(value=default)
            chk = ttk.Checkbutton(self.inputs_container, text=label, variable=var)
            chk.pack(anchor="w", pady=2, padx=5)
            self.input_widgets[var_name] = var

        if cmd == "create_repo":
            add_entry("Repository name", "name")
            add_entry("Description", "description")
            add_checkbox("Private", "private")
            add_checkbox("Auto‑init", "auto_init", default=True)
        elif cmd == "get_repo":
            add_entry("Owner", "owner")
            add_entry("Repo", "repo")
        elif cmd == "list_repos":
            add_entry("Visibility (all/public/private)", "visibility", default="all")
            add_entry("Limit", "limit", default="30")
        elif cmd == "update_repo":
            add_entry("Owner", "owner")
            add_entry("Repo", "repo")
            add_entry("New name (optional)", "new_name")
            add_entry("Description (optional)", "description")
            add_checkbox("Private", "private")
        elif cmd == "delete_repo":
            add_entry("Owner", "owner")
            add_entry("Repo", "repo")
            add_checkbox("Confirm deletion", "confirm")
        elif cmd == "generate_readmes":
            add_entry("Owner", "owner")
            add_entry("Repo", "repo")
            add_entry("Branch (optional)", "branch")
            add_text("README prompt (optional)\n– leave empty for\nsimple templates", "prompt")
            add_entry("Groq API key (for AI)", "groq_key", default=llm._setting("GROQ_API_KEY") or "", show="*")
            add_checkbox("Enhance prompt with AI", "enhance", default=True)
            add_checkbox("AI: also write a README in every code folder (slow on Groq free tier)", "folders")
            add_checkbox("Overwrite existing", "overwrite")
            add_checkbox("Create PR", "pr")

    # -------------------------------------------------------------------
    # Collect values, call the appropriate async method, and display output.
    # -------------------------------------------------------------------
    def _run_command(self):
        cmd = self.command_var.get()
        # Gather values from widgets
        def get_val(name):
            w = self.input_widgets.get(name)
            if isinstance(w, tk.BooleanVar):
                return w.get()
            if isinstance(w, tk.Text):
                return w.get("1.0", tk.END).strip()
            return w.get().strip() if w else None

        log.info("Run clicked: %s", cmd)
        if not self.token:
            log.info("Run blocked: not logged in")
            messagebox.showwarning("Login required", "Please click LOGIN first.")
            return

        if cmd == "generate_readmes":
            if not get_val("owner") or not get_val("repo"):
                messagebox.showwarning("Missing input", "Owner and Repo are required.")
                return
            prompt = get_val("prompt") or None
            if prompt and not self._ensure_groq_key():
                return
            payload = GenerateReadmeInput(
                owner=get_val("owner"),
                repo=get_val("repo"),
                branch=get_val("branch") or None,
                overwrite_existing=get_val("overwrite"),
                create_pr=get_val("pr"),
                user_prompt=prompt,
                # Template mode is all about folder READMEs; in AI mode it's opt-in.
                folder_readmes=get_val("folders") if prompt else True,
            )
            self._start_readme_job(payload, enhance=bool(prompt) and get_val("enhance"))
            return

        # Build payloads per command
        mcp = MCPServer(token=self.token)
        try:
            result = None

            if cmd == "create_repo":
                payload = CreateRepoInput(
                    name=get_val("name"),
                    description=get_val("description") or "",
                    private=get_val("private"),
                    auto_init=get_val("auto_init"),
                )
                result = asyncio.run(mcp.create_repo(payload))
            elif cmd == "get_repo":
                payload = RepoIdentifier(owner=get_val("owner"), repo=get_val("repo"))
                result = asyncio.run(mcp.get_repo(payload))
            elif cmd == "list_repos":
                payload = ListReposInput(
                    visibility=get_val("visibility") or "all",
                    limit=int(get_val("limit") or 30),
                )
                result = asyncio.run(mcp.list_repos(payload))
            elif cmd == "update_repo":
                payload = UpdateRepoInput(
                    owner=get_val("owner"),
                    repo=get_val("repo"),
                    new_name=get_val("new_name") or None,
                    description=get_val("description") or None,
                    private=get_val("private") if get_val("private") is not None else None,
                )
                result = asyncio.run(mcp.update_repo(payload))
            elif cmd == "delete_repo":
                if not get_val("confirm"):
                    messagebox.showwarning("Confirm", "Tick 'Confirm deletion' to delete the repository.")
                    return
                payload = DeleteRepoInput(
                    owner=get_val("owner"),
                    repo=get_val("repo"),
                    confirm=get_val("confirm"),
                )
                # The MCP method returns a dict status
                result = asyncio.run(mcp.delete_repo(payload))
            else:
                messagebox.showerror("Error", f"Unknown command: {cmd}")
                return

            # Display result nicely
            self.output_text.delete("1.0", tk.END)
            if isinstance(result, list):
                pretty = json.dumps([r.dict() for r in result], indent=2)
            elif hasattr(result, "dict"):
                pretty = json.dumps(result.dict(), indent=2)
            else:
                # For simple dicts returned by delete_repo
                pretty = json.dumps(result, indent=2)
            self.output_text.insert(tk.END, pretty)
        except Exception as e:
            messagebox.showerror("Error", str(e))
        finally:
            # Ensure client resources are closed
            try:
                asyncio.run(mcp.close())
            except Exception:
                pass

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main():
    _setup_logging()
    log.info("GUI started")
    app = GitHubAutomationApp()
    app.mainloop()

if __name__ == "__main__":
    main()

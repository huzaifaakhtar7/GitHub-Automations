import asyncio
import json
import logging
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, scrolledtext, messagebox, filedialog

from pydantic import ValidationError

from src.commands import (
    COMMANDS, GROUPS, build_payload, commands_in, confirm_message, execute, field_specs,
    follow_up_for, format_validation_error, get_command, safe_dump, to_jsonable,
)
from src.mcp_server import MCPServer, NoInput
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

# Model fields holding an LLM prompt – their forms also get a Groq key field.
PROMPT_FIELDS = ("user_prompt", "readme_prompt")


def _setup_logging() -> None:
    LOG_PATH.parent.mkdir(exist_ok=True)
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


class _QueueLogHandler(logging.Handler):
    """Mirrors log records into the app's event queue for the live log pane (any thread)."""

    def __init__(self, events: "queue.Queue"):
        super().__init__()
        self.events = events
        self.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))

    def emit(self, record):
        # Tracebacks stay in the log file; one line per record here
        self.events.put(("log", self.format(record).splitlines()[0]))


def _ai_prompt(payload) -> str:
    """The LLM prompt this run will use, or "" when it uses no AI."""
    if getattr(payload, "user_prompt", None):
        return payload.user_prompt
    if getattr(payload, "readme_prompt", None) and getattr(payload, "auto_init", False):
        return payload.readme_prompt
    return ""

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

        self.command_var = tk.StringVar(value=COMMANDS[0].name)
        self.input_widgets = {}
        self.token = get_stored_token()
        # Background threads report back through this queue; only the
        # Tk main loop touches widgets.
        self._events = queue.Queue()
        self._log_handler = _QueueLogHandler(self._events)
        log.addHandler(self._log_handler)
        # Dropdown values loaded from GitHub (e.g. .gitignore templates), by command name
        self._choices_cache = {}
        # Called with the result of the running job (bulk: ask before applying the preview)
        self._after_job = None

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

        # Command selector – one tab per group, one button per registry command
        self.group_tabs = ttk.Notebook(self)
        self.group_tabs.pack(pady=5, fill="x", padx=20)
        self._tab_groups = {}
        for group in GROUPS:
            page = ttk.Frame(self.group_tabs, padding=5)
            self.group_tabs.add(page, text=group)
            self._tab_groups[str(page)] = group
            for i, command in enumerate(commands_in(group)):
                ttk.Radiobutton(
                    page, text=command.name, value=command.name, variable=self.command_var, style="Toolbutton",
                    command=lambda: self._command_changed(self.command_var.get()),
                ).grid(row=i // 7, column=i % 7, sticky="ew", padx=2, pady=2)
        self.group_tabs.bind("<<NotebookTabChanged>>", self._tab_changed)
        self.cmd_help_var = tk.StringVar()
        ttk.Label(self, textvariable=self.cmd_help_var, foreground="#555").pack(fill="x", padx=25)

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

        # Live log of what the app is doing (also written to logs/gui.log)
        log_frame = ttk.LabelFrame(self, text="Activity log")
        log_frame.pack(pady=(0, 10), fill="x", padx=20)
        self.log_text = scrolledtext.ScrolledText(log_frame, wrap="none", height=5, font=("Consolas", 9), state="disabled")
        self.log_text.pack(fill="x")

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
                # Fill dropdowns that need GitHub data now that we can call it
                for spec in field_specs(get_command(self.command_var.get()).input_model):
                    if spec.choices_from and spec.name in self.input_widgets:
                        self._load_choices(spec.choices_from, self.input_widgets[spec.name])
            elif kind == "token_invalid":
                self.token = None
                self.status_var.set("Saved login expired – click LOGIN")
            elif kind == "enhanced":
                prompt_box = self.input_widgets.get("user_prompt")
                if isinstance(prompt_box, tk.Text) and prompt_box.winfo_exists():
                    prompt_box.delete("1.0", tk.END)
                    prompt_box.insert("1.0", event[1])
                self._show_output("✨ Prompt enhanced (see the prompt box).\n⏳ Reading the repo and writing README files with AI… this can take a minute.")
            elif kind == "job_done":
                self.run_btn.state(["!disabled"])
                if event[1] == "logout":
                    self._logout()
                self._show_result(event[1], event[2])
                then, self._after_job = self._after_job, None
                if then is not None:
                    then(event[2])
            elif kind == "job_error":
                self.run_btn.state(["!disabled"])
                self._after_job = None
                self._show_output(f"❌ {event[1]}")
                messagebox.showerror("Error", event[1])
            elif kind == "log":
                self.log_text.configure(state="normal")
                self.log_text.insert(tk.END, event[1] + "\n")
                self.log_text.see(tk.END)
                self.log_text.configure(state="disabled")
            elif kind == "choices":
                self._choices_cache[event[1]] = event[2]
                for box in event[3]:
                    if box.winfo_exists():
                        box.configure(values=event[2])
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
    # Running commands (always in a thread – API and LLM calls take a while)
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
        log.info("Run blocked: no GROQ_API_KEY")
        self._show_output("❌ Groq API key missing – nothing was sent to GitHub.")
        messagebox.showwarning(
            "Groq API key needed",
            "AI README writing needs a free Groq API key.\n\n"
            "1. Open https://console.groq.com/keys and create a key\n"
            "2. Paste it in the 'Groq API key' field and click Run again\n\n"
            "Or clear the README prompt to use a simple template.",
        )
        return False

    def _progress_text(self, command, payload, enhance: bool) -> str:
        if enhance:
            return "⏳ Reading the repo and enhancing your prompt…"
        if command.name == "generate_readmes":
            if payload.user_prompt:
                return "⏳ Reading the repo and writing README files with AI… this can take a minute."
            return "⏳ Generating template README files…"
        if command.name == "create_repo" and payload.auto_init:
            return "⏳ Creating the repository and writing its README" + (" with AI…" if _ai_prompt(payload) else "…")
        return f"⏳ Running {command.name}…"

    def _start_job(self, command, payload, enhance: bool = False):
        self.run_btn.state(["disabled"])
        self._show_output(self._progress_text(command, payload, enhance))
        token = self.token

        async def job():
            mcp = MCPServer.offline() if command.local else MCPServer(token=token)
            try:
                if enhance:
                    payload.user_prompt = await mcp.enhance_readme_prompt(payload)
                    self._events.put(("enhanced", payload.user_prompt))
                return await execute(mcp, command, payload)
            finally:
                await mcp.close()

        def worker():
            # Prompts can be long; log only whether there was one
            # Secret values are masked; prompts can be long, so only whether there was one
            logged = {k: v for k, v in safe_dump(payload).items() if k not in PROMPT_FIELDS}
            log.info("Run started: %s %s enhance=%s", command.name, logged, enhance)
            try:
                result = asyncio.run(job())
                log.info("Run finished: %s %s", command.name, result)
                self._events.put(("job_done", command.name, result))
            except Exception as exc:
                log.exception("Run failed: %s", command.name)
                self._events.put(("job_error", str(exc) or type(exc).__name__))

        threading.Thread(target=worker, daemon=True).start()

    def _show_result(self, name: str, result):
        text = json.dumps(to_jsonable(result), indent=2)
        if name == "read_file":
            self._show_output(f"── {result.path} ({result.size:,} bytes, sha {result.sha[:7]}) ──\n\n{result.content}")
        elif name == "generate_readmes":
            if result.skipped_files:
                text += "\n\nℹ️ Skipped because a README already exists – tick 'Overwrite existing' to replace them."
            if result.note:
                text += f"\n\nℹ️ {result.note}"
            self._show_output(text)
            # Always tell the user plainly what happened
            note = f"\n\n{result.note}" if result.note else ""
            if result.pr_url:
                messagebox.showinfo("Done", f"Created {len(result.created_files)} README file(s) in a Pull Request:\n\n{result.pr_url}\n\nThey appear on your main branch only after you merge the PR.")
            elif result.created_files:
                messagebox.showinfo("Done", "Committed README file(s) to the branch:\n\n" + "\n".join(result.created_files) + note)
            else:
                messagebox.showwarning("Nothing written", "No README was created.\n\n" + (
                    "All of these already exist: " + ", ".join(result.skipped_files) + "\nTick 'Overwrite existing' to replace them."
                    if result.skipped_files else
                    "No folder with code files was found. Write a README prompt to get a root README."
                ))
        elif name == "create_repo":
            self._show_output(text)
            lines = [f"Repository created:\n{result.html_url or result.repo.name}"]
            if result.readme:
                lines.append(f"README: {result.readme} committed.")
            if result.readme_note:
                lines.append(f"Note: {result.readme_note}")
            if result.extra_files:
                lines.append("Also added: " + ", ".join(result.extra_files))
            if result.readme_error or result.extra_files_error:
                if result.readme_error:
                    lines.append(f"README could not be written: {result.readme_error}")
                if result.extra_files_error:
                    lines.append(f"File could not be added: {result.extra_files_error}")
                messagebox.showwarning("Repository created with problems", "\n\n".join(lines))
            else:
                messagebox.showinfo("Done", "\n\n".join(lines))
        else:
            self._show_output(text)
        self._offer_follow_up(name, result)

    def _start_preview(self, command, payload):
        """Bulk commands always run as a dry run first; with 'Dry run' unticked, ask before applying."""
        apply_after = not payload.dry_run

        def ask_to_apply(preview):
            changes = [r.repo for r in preview.results if r.status == "would change"]
            if not apply_after or not changes:
                return
            listed = "\n".join(changes[:25]) + (f"\n… and {len(changes) - 25} more" if len(changes) > 25 else "")
            if messagebox.askyesno("Apply changes?", f"{confirm_message(command, payload)}?\n\n{len(changes)} "
                                   f"repositories:\n{listed}", icon="warning"):
                self._start_job(command, payload.model_copy(update={
                    "dry_run": False, "confirm": True, "repos": changes, "all_repos": False}))
            else:
                log.info("Cancelled after preview: %s", command.name)

        self._after_job = ask_to_apply
        self._start_job(command, payload.model_copy(update={"dry_run": True, "confirm": False}))

    def _offer_follow_up(self, name: str, result):
        """After an AI draft (issue, PR description, review) ask before creating anything from it."""
        follow = follow_up_for(get_command(name), result)
        if follow is None:
            return
        command, args = follow
        preview = "\n".join(f"{k}: {v}" for k, v in args.items() if k not in ("owner", "repo"))
        if len(preview) > 1500:
            preview = preview[:1500] + "\n… (see the Output box for the full text)"
        if messagebox.askyesno(f"Run {command.name}?", f"Run {command.name} on {args.get('owner')}/{args.get('repo')} "
                               f"with this draft?\n\n{preview}"):
            self._start_job(command, build_payload(command, args))

    # -------------------------------------------------------------------
    # When the selected command changes, rebuild the input widgets
    # from the command's input model.
    # -------------------------------------------------------------------
    def _clear_inputs(self):
        for widget in self.inputs_container.winfo_children():
            widget.destroy()
        self.input_widgets.clear()

    def _tab_changed(self, _event=None):
        group = self._tab_groups.get(self.group_tabs.select())
        if group and get_command(self.command_var.get()).group != group:
            self.command_var.set(commands_in(group)[0].name)
            self._command_changed(self.command_var.get())

    def _load_choices(self, source: str, box):
        """Fill an editable dropdown from a list command (e.g. list_licenses) in the background."""
        if source in self._choices_cache:
            box.configure(values=self._choices_cache[source])
            return
        if not self.token:
            return  # loaded after login
        token, command = self.token, get_command(source)

        async def fetch():
            mcp = MCPServer(token=token)
            try:
                return await execute(mcp, command, NoInput())
            finally:
                await mcp.close()

        def worker():
            try:
                items = asyncio.run(fetch())
            except Exception as exc:
                log.info("Could not load %s: %s", source, exc)
                return
            # Licenses come back as objects – their key is what create_repo takes
            values = [item if isinstance(item, str) else item.key for item in items]
            self._events.put(("choices", source, values, [box]))

        threading.Thread(target=worker, daemon=True).start()

    def _command_changed(self, cmd: str):
        self._clear_inputs()
        command = get_command(cmd)
        self.cmd_help_var.set(command.description + ("   ⚠️ destructive" if command.destructive else ""))
        # Keep the tab in step when the command is picked some other way
        for tab, group in self._tab_groups.items():
            if group == command.group and self.group_tabs.select() != tab:
                self.group_tabs.select(tab)

        def labelled_row(label, fill="x", expand=False):
            frame = ttk.Frame(self.inputs_container)
            frame.pack(fill=fill, expand=expand, pady=2, padx=5)
            ttk.Label(frame, text=label, width=32).pack(side="left", anchor="n")
            return frame

        def add_entry(label, var_name, default="", show=""):
            entry = ttk.Entry(labelled_row(label), show=show)
            entry.pack(side="left", fill="x", expand=True)
            entry.insert(0, default)
            self.input_widgets[var_name] = entry

        def add_checkbox(label, var_name, default=False):
            var = tk.BooleanVar(value=default)
            chk = ttk.Checkbutton(self.inputs_container, text=label, variable=var)
            chk.pack(anchor="w", pady=2, padx=5)
            self.input_widgets[var_name] = var

        def browse(entry):
            path = filedialog.askopenfilename(parent=self)
            if path:
                entry.delete(0, tk.END)
                entry.insert(0, path)

        for spec in field_specs(command.input_model):
            if spec.kind == "bool":
                add_checkbox(spec.label, spec.name, default=bool(spec.gui_default))
            elif spec.choices_from:
                # Editable: the list loads from GitHub, but any name can be typed
                box = ttk.Combobox(labelled_row(spec.label))
                box.pack(side="left", fill="x", expand=True)
                self.input_widgets[spec.name] = box
                self._load_choices(spec.choices_from, box)
            elif spec.file:
                row = labelled_row(spec.label)
                entry = ttk.Entry(row)
                entry.pack(side="left", fill="x", expand=True)
                ttk.Button(row, text="Browse…", command=lambda e=entry: browse(e)).pack(side="left", padx=5)
                self.input_widgets[spec.name] = entry
            elif spec.kind == "int" and not spec.nullable:
                box = ttk.Spinbox(labelled_row(spec.label), from_=0, to=1_000_000, increment=1)
                box.pack(side="left")
                box.set(str(spec.default if spec.default is not None else 0))
                self.input_widgets[spec.name] = box
            elif spec.kind == "list":
                add_entry(spec.label + " (comma-separated)", spec.name, default=", ".join(spec.default or []))
            elif spec.choices:
                # An empty choice means "leave unchanged"
                values = ([""] if spec.nullable else []) + spec.choices
                box = ttk.Combobox(labelled_row(spec.label), values=values, state="readonly")
                box.pack(side="left", fill="x", expand=True)
                box.set("" if spec.default is None else str(spec.default))
                self.input_widgets[spec.name] = box
            elif spec.multiline:
                # File content gets a bigger editor box that does not wrap lines
                editor = spec.name == "content"
                box = scrolledtext.ScrolledText(labelled_row(spec.label, "both", True), wrap="none" if editor else "word",
                                                height=14 if editor else 6, font=("Consolas", 10), undo=editor)
                box.pack(side="left", fill="both", expand=True)
                self.input_widgets[spec.name] = box
            else:
                add_entry(spec.label, spec.name, default="" if spec.default is None else str(spec.default),
                          show="*" if spec.secret else "")
            if spec.name in PROMPT_FIELDS:
                add_entry("Groq API key (for AI)", "groq_key", default=llm._setting("GROQ_API_KEY") or "", show="*")
                if command.name == "generate_readmes":
                    add_checkbox("Enhance prompt with AI", "enhance", default=True)

    # -------------------------------------------------------------------
    # Collect values, validate them with the command's model, run it.
    # -------------------------------------------------------------------
    def _collect(self, command) -> dict:
        data = {}
        for spec in field_specs(command.input_model):
            w = self.input_widgets.get(spec.name)
            if isinstance(w, tk.BooleanVar):
                data[spec.name] = w.get()
                continue
            if isinstance(w, tk.Text):
                value = w.get("1.0", "end-1c")
                # File content is written exactly as typed; other boxes are trimmed
                if spec.name != "content":
                    value = value.strip()
            else:
                value = w.get().strip()
            # Empty means "use the default" / "keep as is"
            if value.strip():
                data[spec.name] = value
        return data

    def _run_command(self):
        command = get_command(self.command_var.get())
        log.info("Run clicked: %s", command.name)
        if not self.token and not command.local:
            log.info("Run blocked: not logged in")
            messagebox.showwarning("Login required", "Please click LOGIN first.")
            return
        try:
            payload = build_payload(command, self._collect(command))
        except ValidationError as exc:
            messagebox.showwarning("Missing or invalid input", format_validation_error(exc))
            return

        if command.name == "generate_readmes" and not payload.user_prompt:
            # Template mode is all about folder READMEs; in AI mode it's opt-in.
            payload.folder_readmes = True
        if _ai_prompt(payload) and not self._ensure_groq_key():
            return
        if command.preview:
            self._start_preview(command, payload)
            return
        if command.destructive:
            if not getattr(payload, "confirm", True):
                title = command.input_model.model_fields["confirm"].title
                messagebox.showwarning("Confirm", f"Tick '{title}' to run this command.")
                return
            action = confirm_message(command, payload)
            if not messagebox.askyesno("Are you sure?", f"{action}?\n\nThis cannot be undone. Continue?", icon="warning"):
                log.info("Cancelled at confirmation: %s", action)
                return
        enhance = command.name == "generate_readmes" and bool(payload.user_prompt) and self.input_widgets["enhance"].get()
        self._start_job(command, payload, enhance)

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

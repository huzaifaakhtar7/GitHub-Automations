import asyncio
import json
import logging
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, scrolledtext, messagebox

from pydantic import ValidationError

from src.commands import COMMANDS, build_payload, execute, field_specs, format_validation_error, get_command, to_jsonable
from src.mcp_server import MCPServer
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

        # Command selector – every command from the registry
        cmd_frame = ttk.Frame(self)
        cmd_frame.pack(pady=5, fill="x", padx=20)
        ttk.Label(cmd_frame, text="Command:", font=("Helvetica", 12)).pack(side="left")
        cmd_menu = ttk.OptionMenu(
            cmd_frame,
            self.command_var,
            self.command_var.get(),
            *[c.name for c in COMMANDS],
            command=self._command_changed,
        )
        cmd_menu.pack(side="left", padx=10)
        self.cmd_help_var = tk.StringVar()
        ttk.Label(cmd_frame, textvariable=self.cmd_help_var, foreground="#555").pack(side="left", padx=10)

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
            elif kind == "enhanced":
                prompt_box = self.input_widgets.get("user_prompt")
                if isinstance(prompt_box, tk.Text) and prompt_box.winfo_exists():
                    prompt_box.delete("1.0", tk.END)
                    prompt_box.insert("1.0", event[1])
                self._show_output("✨ Prompt enhanced (see the prompt box).\n⏳ Reading the repo and writing README files with AI… this can take a minute.")
            elif kind == "job_done":
                self.run_btn.state(["!disabled"])
                self._show_result(event[1], event[2])
            elif kind == "job_error":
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
            mcp = MCPServer(token=token)
            try:
                if enhance:
                    payload.user_prompt = await mcp.enhance_readme_prompt(payload)
                    self._events.put(("enhanced", payload.user_prompt))
                return await execute(mcp, command, payload)
            finally:
                await mcp.close()

        def worker():
            # Prompts can be long; log only whether there was one
            log.info("Run started: %s %s enhance=%s", command.name,
                     payload.model_dump(exclude=set(PROMPT_FIELDS)), enhance)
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
        if name == "generate_readmes":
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
            if result.readme_error:
                lines.append(f"README could not be written: {result.readme_error}")
                messagebox.showwarning("Repository created, README failed", "\n\n".join(lines))
            else:
                messagebox.showinfo("Done", "\n\n".join(lines))
        else:
            self._show_output(text)

    # -------------------------------------------------------------------
    # When the selected command changes, rebuild the input widgets
    # from the command's input model.
    # -------------------------------------------------------------------
    def _clear_inputs(self):
        for widget in self.inputs_container.winfo_children():
            widget.destroy()
        self.input_widgets.clear()

    def _command_changed(self, cmd: str):
        self._clear_inputs()
        command = get_command(cmd)
        self.cmd_help_var.set(command.description)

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

        for spec in field_specs(command.input_model):
            if spec.kind == "bool":
                add_checkbox(spec.label, spec.name, default=bool(spec.gui_default))
            elif spec.choices:
                # An empty choice means "leave unchanged"
                values = ([""] if spec.nullable else []) + spec.choices
                box = ttk.Combobox(labelled_row(spec.label), values=values, state="readonly")
                box.pack(side="left", fill="x", expand=True)
                box.set("" if spec.default is None else str(spec.default))
                self.input_widgets[spec.name] = box
            elif spec.multiline:
                box = scrolledtext.ScrolledText(labelled_row(spec.label, "both", True), wrap="word", height=6, font=("Consolas", 10))
                box.pack(side="left", fill="both", expand=True)
                self.input_widgets[spec.name] = box
            else:
                add_entry(spec.label, spec.name, default="" if spec.default is None else str(spec.default))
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
            value = w.get("1.0", tk.END).strip() if isinstance(w, tk.Text) else w.get().strip()
            # Empty means "use the default" / "keep as is"
            if value:
                data[spec.name] = value
        return data

    def _run_command(self):
        command = get_command(self.command_var.get())
        log.info("Run clicked: %s", command.name)
        if not self.token:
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
        if command.destructive:
            if not getattr(payload, "confirm", True):
                messagebox.showwarning("Confirm", "Tick 'Confirm deletion' to run this command.")
                return
            if not messagebox.askyesno("Are you sure?", f"{command.name} cannot be undone.\n\nContinue?"):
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
